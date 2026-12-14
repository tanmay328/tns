"""Virtual fragmented MP4 (fMP4) slicing for progressive hourly MP4 recordings.

Compacted hourly recordings (``YYYY-MM-DD_HH-00.mp4``) are written as single
progressive ISO BMFF MP4 files with ``-movflags +faststart`` so direct HTML5
``<video>`` scrubbing and downloads work cleanly. However, HLS.js MSE requires
fragmented fMP4 segments containing ``moof`` atoms; feeding a whole progressive
hourly MP4 into an fMP4 HLS playlist causes ``MP4Demuxer.probe`` to fail and
mis-probe random H.264 bytes as an audio stream
(``Attempting to append to the audio SourceBuffer, but it does not exist``).

This module indexes only the ``moov`` box (~1 MB) of a progressive MP4 on
demand and synthesizes a standard ISO BMFF ``init.mp4`` plus GOP-aligned
~5-second ``[styp + moof + mdat]`` fragments in memory without modifying or
re-encoding recordings on disk.
"""

from __future__ import annotations

import logging
import os
import struct
import threading
from array import array
from collections import OrderedDict
from dataclasses import dataclass
from typing import BinaryIO

LOGGER = logging.getLogger(__name__)

_DEFAULT_SEGMENT_SECONDS = 5.0
_MAX_CACHED_INDEXES = 32
_MAX_MOOV_BYTES = 128 * 1024 * 1024  # Guard against corrupt headers

_BOX_HEADER_SIZE = 8
_FULL_BOX_HEADER_SIZE = 12
_EXTENDED_BOX_HEADER_SIZE = 16
_TIMESCALE_V0_MIN_BYTES = 20
_TIMESCALE_V1_MIN_BYTES = 28

_MEDIA_HANDLER_TYPES = {b"vide", b"soun"}

_VIDEO_SYNC_SAMPLE_FLAG = 0x02000000
_VIDEO_NON_SYNC_SAMPLE_FLAG = 0x01010000
_AUDIO_SYNC_SAMPLE_FLAG = 0x02000000

_TFHD_DEFAULT_BASE_IS_MOOF = 0x020000
_TRUN_DATA_OFFSET_PRESENT = 0x000001
_TRUN_SAMPLE_DURATION_PRESENT = 0x000100
_TRUN_SAMPLE_SIZE_PRESENT = 0x000200
_TRUN_SAMPLE_FLAGS_PRESENT = 0x000400
_TRUN_SAMPLE_CTS_OFFSET_PRESENT = 0x000800


@dataclass(frozen=True)
class VirtualSegmentSpec:
    """Metadata describing one GOP-aligned virtual fMP4 segment."""

    seq: int
    start_offset_seconds: float
    duration_seconds: float
    v_start: int
    v_end: int
    a_start: int
    a_end: int


@dataclass
class _TrackSampleTable:
    """Compact sample index for one progressive MP4 track."""

    handler_type: bytes
    track_id: int
    timescale: int
    timeline_offset_ticks: int
    tkhd_box: bytes
    mdhd_box: bytes
    hdlr_box: bytes
    media_header_box: bytes
    dinf_box: bytes
    stsd_box: bytes
    durations: array
    dts_starts: array
    cts_offsets: array | None
    sizes: array
    offsets: array
    sync_samples: list[int]
    sync_sample_set: frozenset[int]


@dataclass
class Mp4HourlyIndex:
    """Cached fMP4 virtualization index for one progressive hourly MP4 file."""

    path: str
    file_size: int
    mtime_ns: int
    init_segment: bytes
    video: _TrackSampleTable
    audio: _TrackSampleTable | None
    segments: list[VirtualSegmentSpec]


_INDEX_CACHE_LOCK = threading.Lock()
_INDEX_CACHE: OrderedDict[tuple[str, int, int], Mp4HourlyIndex | None] = OrderedDict()


def clear_hourly_fmp4_cache() -> None:
    """Clear the in-memory progressive MP4 index cache."""
    with _INDEX_CACHE_LOCK:
        _INDEX_CACHE.clear()


def _box(box_type: bytes, payload: bytes) -> bytes:
    """Wrap payload in an ISO BMFF 32-bit size + 4CC box."""
    return struct.pack(">I4s", 8 + len(payload), box_type) + payload


def _full_box(box_type: bytes, version: int, flags: int, body: bytes) -> bytes:
    """Wrap body in an ISO BMFF FullBox (version + 24-bit flags)."""
    header = struct.pack(">I", ((version & 0xFF) << 24) | (flags & 0xFFFFFF))
    return _box(box_type, header + body)


def _iter_boxes(
    buf: bytes, start: int = 0, end: int | None = None
) -> list[tuple[bytes, int, int, int]]:
    """Parse child ISO BMFF boxes inside ``buf[start:end]``.

    Returns tuples of ``(box_type, box_start, content_start, box_end)``.
    """
    if end is None:
        end = len(buf)
    result: list[tuple[bytes, int, int, int]] = []
    pos = start
    while pos + 8 <= end:
        size, box_type = struct.unpack_from(">I4s", buf, pos)
        hdr_size = 8
        if size == 1:
            if pos + 16 > end:
                break
            size = struct.unpack_from(">Q", buf, pos + 8)[0]
            hdr_size = 16
        elif size == 0:
            size = end - pos
        if size < hdr_size or pos + size > end:
            break
        result.append((box_type, pos, pos + hdr_size, pos + size))
        pos += size
    return result


def _find_box(
    buf: bytes, target_type: bytes, start: int = 0, end: int | None = None
) -> tuple[int, int, int] | None:
    """Find the first box with ``target_type`` in ``buf[start:end]``."""
    for box_type, box_start, content_start, box_end in _iter_boxes(buf, start, end):
        if box_type == target_type:
            return box_start, content_start, box_end
    return None


def _zero_box_duration(box_bytes: bytes, *, offset_v0: int, offset_v1: int) -> bytes:
    """Return a copy of a versioned FullBox with its duration field zeroed."""
    if len(box_bytes) < _FULL_BOX_HEADER_SIZE:
        return box_bytes
    version = box_bytes[_BOX_HEADER_SIZE]
    buf = bytearray(box_bytes)
    if version == 0 and len(buf) >= _BOX_HEADER_SIZE + offset_v0 + 4:
        buf[_BOX_HEADER_SIZE + offset_v0 : _BOX_HEADER_SIZE + offset_v0 + 4] = (
            b"\x00\x00\x00\x00"
        )
    elif version == 1 and len(buf) >= _BOX_HEADER_SIZE + offset_v1 + 8:
        buf[_BOX_HEADER_SIZE + offset_v1 : _BOX_HEADER_SIZE + offset_v1 + 8] = (
            b"\x00" * 8
        )
    return bytes(buf)


def _parse_mvhd_timescale(mvhd_content: bytes) -> tuple[int, bytes]:
    """Extract ``timescale`` from ``mvhd`` content bytes."""
    if len(mvhd_content) < _TIMESCALE_V0_MIN_BYTES:
        raise ValueError("Truncated mvhd box")
    version = mvhd_content[0]
    if version == 0:
        timescale = struct.unpack_from(">I", mvhd_content, 12)[0]
    else:
        if len(mvhd_content) < _TIMESCALE_V1_MIN_BYTES:
            raise ValueError("Truncated v1 mvhd box")
        timescale = struct.unpack_from(">I", mvhd_content, 20)[0]
    return max(int(timescale), 1), mvhd_content


def _parse_tkhd_id(tkhd_content: bytes) -> int:
    """Extract track_ID from ``tkhd`` content bytes."""
    if len(tkhd_content) < _EXTENDED_BOX_HEADER_SIZE:
        raise ValueError("Truncated tkhd box")
    version = tkhd_content[0]
    offset = 12 if version == 0 else 20
    if len(tkhd_content) < offset + 4:
        raise ValueError("Truncated tkhd track_ID")
    return int(struct.unpack_from(">I", tkhd_content, offset)[0])


def _parse_mdhd_timescale(mdhd_content: bytes) -> int:
    """Extract timescale from ``mdhd`` content bytes."""
    if len(mdhd_content) < _TIMESCALE_V0_MIN_BYTES:
        raise ValueError("Truncated mdhd box")
    version = mdhd_content[0]
    offset = 12 if version == 0 else 20
    if len(mdhd_content) < offset + 4:
        raise ValueError("Truncated mdhd timescale")
    return max(int(struct.unpack_from(">I", mdhd_content, offset)[0]), 1)


def _parse_elst_offset_seconds(
    edts_content: bytes, mvhd_timescale: int, track_timescale: int
) -> float:
    """Compute initial presentation offset in seconds from an ``edts``/``elst`` box."""
    elst_loc = _find_box(edts_content, b"elst")
    if not elst_loc:
        return 0.0
    _, content_start, content_end = elst_loc
    data = edts_content[content_start:content_end]
    if len(data) < _BOX_HEADER_SIZE:
        return 0.0
    version = data[0]
    entry_count = struct.unpack_from(">I", data, 4)[0]
    pos = _BOX_HEADER_SIZE
    empty_mvhd_ticks = 0
    for _ in range(entry_count):
        if version == 0:
            if pos + 12 > len(data):
                break
            seg_dur, media_time, _rate, _frac = struct.unpack_from(">IiHH", data, pos)
            pos += 12
        else:
            if pos + 20 > len(data):
                break
            seg_dur, media_time, _rate, _frac = struct.unpack_from(">QqHH", data, pos)
            pos += 20
        if media_time < 0:
            empty_mvhd_ticks += seg_dur
        else:
            return (empty_mvhd_ticks / mvhd_timescale) - (media_time / track_timescale)
    return empty_mvhd_ticks / mvhd_timescale


def _parse_stts(content: bytes) -> tuple[array, array]:
    """Decode ``stts`` into sample durations and prefix DTS array."""
    if len(content) < _BOX_HEADER_SIZE:
        raise ValueError("Truncated stts box")
    entry_count = struct.unpack_from(">I", content, 4)[0]
    durations = array("I")
    dts_starts = array("Q", [0])
    cur_dts = 0
    pos = _BOX_HEADER_SIZE
    limit = min(len(content), pos + entry_count * 8)
    while pos + 8 <= limit:
        sample_count, sample_delta = struct.unpack_from(">II", content, pos)
        pos += 8
        delta = max(int(sample_delta), 1)
        durations.extend([delta] * sample_count)
        for _ in range(sample_count):
            cur_dts += delta
            dts_starts.append(cur_dts)
    return durations, dts_starts


def _parse_ctts(content: bytes, expected_samples: int) -> array | None:
    """Decode ``ctts`` composition time offsets if present and non-zero."""
    if len(content) < _BOX_HEADER_SIZE:
        return None
    version = content[0]
    entry_count = struct.unpack_from(">I", content, 4)[0]
    offsets = array("i")
    pos = _BOX_HEADER_SIZE
    limit = min(len(content), pos + entry_count * 8)
    fmt = ">Ii" if version == 1 else ">II"
    has_non_zero = False
    while pos + 8 <= limit and len(offsets) < expected_samples:
        sample_count, comp_offset = struct.unpack_from(fmt, content, pos)
        pos += 8
        if comp_offset != 0:
            has_non_zero = True
        take = min(sample_count, expected_samples - len(offsets))
        offsets.extend([int(comp_offset)] * take)
    if not has_non_zero or not offsets:
        return None
    while len(offsets) < expected_samples:
        offsets.append(0)
    return offsets


def _parse_stsz(content: bytes) -> array:
    """Decode ``stsz`` sample byte sizes."""
    if len(content) < _FULL_BOX_HEADER_SIZE:
        raise ValueError("Truncated stsz box")
    uniform_size, sample_count = struct.unpack_from(">II", content, 4)
    if uniform_size != 0:
        return array("I", [uniform_size] * sample_count)
    pos = _FULL_BOX_HEADER_SIZE
    end = min(len(content), pos + sample_count * 4)
    count = max((end - pos) // 4, 0)
    return array("I", struct.unpack_from(f">{count}I", content, pos))


def _parse_chunk_offsets(stbl_buf: bytes, stbl_start: int, stbl_end: int) -> list[int]:
    """Decode ``stco`` (32-bit) or ``co64`` (64-bit) chunk file offsets."""
    stco_loc = _find_box(stbl_buf, b"stco", stbl_start, stbl_end)
    if stco_loc:
        _, cs, ce = stco_loc
        entry_count = struct.unpack_from(">I", stbl_buf, cs + 4)[0]
        count = min(entry_count, (ce - (cs + 8)) // 4)
        return list(struct.unpack_from(f">{count}I", stbl_buf, cs + 8))

    co64_loc = _find_box(stbl_buf, b"co64", stbl_start, stbl_end)
    if co64_loc:
        _, cs, ce = co64_loc
        entry_count = struct.unpack_from(">I", stbl_buf, cs + 4)[0]
        count = min(entry_count, (ce - (cs + 8)) // 8)
        return list(struct.unpack_from(f">{count}Q", stbl_buf, cs + 8))

    raise ValueError("Missing stco/co64 box")


def _compute_sample_offsets(
    stsc_content: bytes, chunk_offsets: list[int], sizes: array
) -> array:
    """Expand ``stsc`` + chunk offsets + ``stsz`` sizes into per-sample file offsets."""
    if len(stsc_content) < _BOX_HEADER_SIZE:
        raise ValueError("Truncated stsc box")
    entry_count = struct.unpack_from(">I", stsc_content, 4)[0]
    runs: list[tuple[int, int]] = []
    pos = _BOX_HEADER_SIZE
    limit = min(len(stsc_content), pos + entry_count * 12)
    while pos + 12 <= limit:
        first_chunk, samples_per_chunk, _desc = struct.unpack_from(
            ">III", stsc_content, pos
        )
        pos += 12
        runs.append((first_chunk, samples_per_chunk))
    if not runs:
        raise ValueError("Empty stsc box")

    offsets = array("Q")
    sample_idx = 0
    total_samples = len(sizes)
    num_chunks = len(chunk_offsets)
    run_idx = 0

    for chunk_idx in range(num_chunks):
        chunk_num = chunk_idx + 1
        while run_idx + 1 < len(runs) and chunk_num >= runs[run_idx + 1][0]:
            run_idx += 1
        samples_in_chunk = runs[run_idx][1]
        cur_offset = chunk_offsets[chunk_idx]
        for _ in range(samples_in_chunk):
            if sample_idx >= total_samples:
                break
            offsets.append(cur_offset)
            cur_offset += sizes[sample_idx]
            sample_idx += 1
        if sample_idx >= total_samples:
            break

    return offsets


def _parse_stss(content: bytes, num_samples: int) -> list[int]:
    """Decode ``stss`` 1-based sync sample indices into 0-based sorted indices."""
    if len(content) < _BOX_HEADER_SIZE:
        return []
    entry_count = struct.unpack_from(">I", content, 4)[0]
    pos = _BOX_HEADER_SIZE
    count = min(entry_count, (len(content) - pos) // 4)
    raw = struct.unpack_from(f">{count}I", content, pos)
    return [idx - 1 for idx in raw if 1 <= idx <= num_samples]


def _parse_track(
    moov_buf: bytes,
    trak_start: int,
    trak_end: int,
    mvhd_timescale: int,
) -> tuple[_TrackSampleTable, float] | None:
    """Parse one ``trak`` box if it is a playable ``vide`` or ``soun`` track."""
    tkhd_loc = _find_box(moov_buf, b"tkhd", trak_start, trak_end)
    mdia_loc = _find_box(moov_buf, b"mdia", trak_start, trak_end)
    if not tkhd_loc or not mdia_loc:
        return None

    tkhd_box = moov_buf[tkhd_loc[0] : tkhd_loc[2]]
    track_id = _parse_tkhd_id(moov_buf[tkhd_loc[1] : tkhd_loc[2]])

    mdia_start, mdia_content_start, mdia_end = mdia_loc
    _ = mdia_start
    mdhd_loc = _find_box(moov_buf, b"mdhd", mdia_content_start, mdia_end)
    hdlr_loc = _find_box(moov_buf, b"hdlr", mdia_content_start, mdia_end)
    minf_loc = _find_box(moov_buf, b"minf", mdia_content_start, mdia_end)
    if not mdhd_loc or not hdlr_loc or not minf_loc:
        return None

    hdlr_content = moov_buf[hdlr_loc[1] : hdlr_loc[2]]
    if len(hdlr_content) < _FULL_BOX_HEADER_SIZE:
        return None
    handler_type = hdlr_content[8:12]
    if handler_type not in _MEDIA_HANDLER_TYPES:
        return None

    mdhd_box = moov_buf[mdhd_loc[0] : mdhd_loc[2]]
    hdlr_box = moov_buf[hdlr_loc[0] : hdlr_loc[2]]
    track_timescale = _parse_mdhd_timescale(moov_buf[mdhd_loc[1] : mdhd_loc[2]])

    edts_loc = _find_box(moov_buf, b"edts", trak_start, trak_end)
    offset_seconds = (
        _parse_elst_offset_seconds(
            moov_buf[edts_loc[1] : edts_loc[2]], mvhd_timescale, track_timescale
        )
        if edts_loc
        else 0.0
    )

    _, minf_cs, minf_end = minf_loc
    header_tag = b"vmhd" if handler_type == b"vide" else b"smhd"
    mh_loc = _find_box(moov_buf, header_tag, minf_cs, minf_end)
    dinf_loc = _find_box(moov_buf, b"dinf", minf_cs, minf_end)
    stbl_loc = _find_box(moov_buf, b"stbl", minf_cs, minf_end)
    if not mh_loc or not dinf_loc or not stbl_loc:
        return None

    media_header_box = moov_buf[mh_loc[0] : mh_loc[2]]
    dinf_box = moov_buf[dinf_loc[0] : dinf_loc[2]]
    _, stbl_cs, stbl_end = stbl_loc

    stsd_loc = _find_box(moov_buf, b"stsd", stbl_cs, stbl_end)
    stts_loc = _find_box(moov_buf, b"stts", stbl_cs, stbl_end)
    stsc_loc = _find_box(moov_buf, b"stsc", stbl_cs, stbl_end)
    stsz_loc = _find_box(moov_buf, b"stsz", stbl_cs, stbl_end)
    if not stsd_loc or not stts_loc or not stsc_loc or not stsz_loc:
        return None

    stsd_box = moov_buf[stsd_loc[0] : stsd_loc[2]]
    durations, dts_starts = _parse_stts(moov_buf[stts_loc[1] : stts_loc[2]])
    sizes = _parse_stsz(moov_buf[stsz_loc[1] : stsz_loc[2]])
    if not sizes or not durations:
        return None

    num_samples = min(len(sizes), len(durations))
    if len(sizes) != num_samples:
        sizes = sizes[:num_samples]
    if len(durations) != num_samples:
        durations = durations[:num_samples]
        dts_starts = dts_starts[: num_samples + 1]

    chunk_offsets = _parse_chunk_offsets(moov_buf, stbl_cs, stbl_end)
    offsets = _compute_sample_offsets(
        moov_buf[stsc_loc[1] : stsc_loc[2]], chunk_offsets, sizes
    )
    if len(offsets) < num_samples:
        num_samples = len(offsets)
        sizes = sizes[:num_samples]
        durations = durations[:num_samples]
        dts_starts = dts_starts[: num_samples + 1]
    if num_samples == 0:
        return None

    ctts_loc = _find_box(moov_buf, b"ctts", stbl_cs, stbl_end)
    cts_offsets = (
        _parse_ctts(moov_buf[ctts_loc[1] : ctts_loc[2]], num_samples)
        if ctts_loc
        else None
    )

    if handler_type == b"vide":
        stss_loc = _find_box(moov_buf, b"stss", stbl_cs, stbl_end)
        if stss_loc:
            sync_samples = _parse_stss(moov_buf[stss_loc[1] : stss_loc[2]], num_samples)
            if not sync_samples:
                sync_samples = [0]
        else:
            sync_samples = list(range(num_samples))
    else:
        sync_samples = []

    table = _TrackSampleTable(
        handler_type=handler_type,
        track_id=track_id,
        timescale=track_timescale,
        timeline_offset_ticks=0,
        tkhd_box=tkhd_box,
        mdhd_box=mdhd_box,
        hdlr_box=hdlr_box,
        media_header_box=media_header_box,
        dinf_box=dinf_box,
        stsd_box=stsd_box,
        durations=durations,
        dts_starts=dts_starts,
        cts_offsets=cts_offsets,
        sizes=sizes,
        offsets=offsets,
        sync_samples=sync_samples,
        sync_sample_set=frozenset(sync_samples),
    )
    return table, offset_seconds


def _build_init_segment(
    mvhd_content: bytes,
    tracks: list[_TrackSampleTable],
) -> bytes:
    """Build a fragmented MP4 ``ftyp + moov(mvhd, trak..., mvex(trex...))`` init box."""
    ftyp = _box(b"ftyp", b"iso5\x00\x00\x02\x00iso5iso6mp41")
    empty_stts = _full_box(b"stts", 0, 0, struct.pack(">I", 0))
    empty_stsc = _full_box(b"stsc", 0, 0, struct.pack(">I", 0))
    empty_stsz = _full_box(b"stsz", 0, 0, struct.pack(">II", 0, 0))
    empty_stco = _full_box(b"stco", 0, 0, struct.pack(">I", 0))

    mvhd_box = _zero_box_duration(
        _box(b"mvhd", mvhd_content), offset_v0=16, offset_v1=24
    )
    moov_children: list[bytes] = [mvhd_box]
    trex_boxes: list[bytes] = []

    for track in tracks:
        stbl = _box(
            b"stbl",
            track.stsd_box + empty_stts + empty_stsc + empty_stsz + empty_stco,
        )
        minf = _box(b"minf", track.media_header_box + track.dinf_box + stbl)
        mdhd = _zero_box_duration(track.mdhd_box, offset_v0=16, offset_v1=24)
        mdia = _box(b"mdia", mdhd + track.hdlr_box + minf)
        tkhd = _zero_box_duration(track.tkhd_box, offset_v0=20, offset_v1=28)
        moov_children.append(_box(b"trak", tkhd + mdia))

        trex = _full_box(
            b"trex",
            0,
            0,
            struct.pack(">IIIII", track.track_id, 1, 0, 0, 0),
        )
        trex_boxes.append(trex)

    moov_children.append(_box(b"mvex", b"".join(trex_boxes)))
    return ftyp + _box(b"moov", b"".join(moov_children))


def _partition_segments(
    video: _TrackSampleTable,
    audio: _TrackSampleTable | None,
    *,
    target_seconds: float,
) -> list[VirtualSegmentSpec]:
    """Partition video keyframes (and corresponding audio samples) into segments."""
    num_video = len(video.sizes)
    v_boundaries: list[int] = [0]
    seg_start_idx = 0

    for kf_idx in video.sync_samples:
        if kf_idx <= seg_start_idx:
            continue
        elapsed = (
            video.dts_starts[kf_idx] - video.dts_starts[seg_start_idx]
        ) / video.timescale
        if elapsed >= target_seconds:
            v_boundaries.append(kf_idx)
            seg_start_idx = kf_idx

    if v_boundaries[-1] != num_video:
        v_boundaries.append(num_video)

    num_audio = len(audio.sizes) if audio is not None else 0
    a_cursor = 0
    segments: list[VirtualSegmentSpec] = []

    for seq in range(len(v_boundaries) - 1):
        v_start = v_boundaries[seq]
        v_end = v_boundaries[seq + 1]
        if v_end <= v_start:
            continue

        start_sec = (
            video.dts_starts[v_start] + video.timeline_offset_ticks
        ) / video.timescale
        end_sec = (
            video.dts_starts[v_end] + video.timeline_offset_ticks
        ) / video.timescale
        duration_sec = max(end_sec - start_sec, 0.001)

        a_start = a_cursor
        if audio is None or seq == len(v_boundaries) - 2:
            a_end = num_audio
        else:
            a_end = a_start
            while a_end < num_audio:
                a_sec = (
                    audio.dts_starts[a_end] + audio.timeline_offset_ticks
                ) / audio.timescale
                if a_sec >= end_sec:
                    break
                a_end += 1
        a_cursor = a_end

        segments.append(
            VirtualSegmentSpec(
                seq=len(segments),
                start_offset_seconds=start_sec,
                duration_seconds=duration_sec,
                v_start=v_start,
                v_end=v_end,
                a_start=a_start,
                a_end=a_end,
            )
        )

    return segments


def _read_moov_bytes(path: str) -> bytes | None:
    """Read only the ``moov`` box bytes from a progressive MP4 file."""
    file_size = os.path.getsize(path)
    pos = 0
    with open(path, "rb") as fh:
        while pos + 8 <= file_size:
            fh.seek(pos)
            hdr = fh.read(_EXTENDED_BOX_HEADER_SIZE)
            if len(hdr) < _BOX_HEADER_SIZE:
                return None
            size, box_type = struct.unpack_from(">I4s", hdr, 0)
            if size == 1:
                if len(hdr) < _EXTENDED_BOX_HEADER_SIZE:
                    return None
                size = struct.unpack_from(">Q", hdr, 8)[0]
                hdr_size = _EXTENDED_BOX_HEADER_SIZE
            elif size == 0:
                size = file_size - pos
                hdr_size = _BOX_HEADER_SIZE
            else:
                hdr_size = _BOX_HEADER_SIZE
            if size < hdr_size or pos + size > file_size:
                return None
            if box_type == b"moov":
                if size > _MAX_MOOV_BYTES:
                    return None
                fh.seek(pos)
                data = fh.read(size)
                return data if len(data) == size else None
            if box_type == b"moof":
                # Already fragmented fMP4
                return None
            pos += size
    return None


def _build_hourly_fmp4_index(
    path: str, file_size: int, mtime_ns: int
) -> Mp4HourlyIndex | None:
    """Parse ``moov`` and construct an in-memory ``Mp4HourlyIndex``."""
    moov_bytes = _read_moov_bytes(path)
    if moov_bytes is None:
        return None

    # Ignore top-level moov header
    inner_start = 16 if struct.unpack_from(">I", moov_bytes, 0)[0] == 1 else 8
    inner_end = len(moov_bytes)

    if _find_box(moov_bytes, b"mvex", inner_start, inner_end) is not None:
        return None

    mvhd_loc = _find_box(moov_bytes, b"mvhd", inner_start, inner_end)
    if not mvhd_loc:
        return None
    mvhd_timescale, mvhd_content = _parse_mvhd_timescale(
        moov_bytes[mvhd_loc[1] : mvhd_loc[2]]
    )

    parsed_tracks: list[tuple[_TrackSampleTable, float]] = []
    for box_type, _bs, cs, be in _iter_boxes(moov_bytes, inner_start, inner_end):
        if box_type == b"trak":
            parsed = _parse_track(moov_bytes, cs, be, mvhd_timescale)
            if parsed is not None:
                parsed_tracks.append(parsed)

    video_entry = next(
        ((t, off) for t, off in parsed_tracks if t.handler_type == b"vide"), None
    )
    if video_entry is None:
        return None
    audio_entry = next(
        ((t, off) for t, off in parsed_tracks if t.handler_type == b"soun"), None
    )

    active_entries = [video_entry] + ([audio_entry] if audio_entry is not None else [])
    min_offset_sec = min(off for _, off in active_entries)
    for track, off_sec in active_entries:
        rel_sec = max(off_sec - min_offset_sec, 0.0)
        track.timeline_offset_ticks = round(rel_sec * track.timescale)

    tracks_for_init = [t for t, _ in active_entries]
    init_segment = _build_init_segment(mvhd_content, tracks_for_init)

    video_track = video_entry[0]
    audio_track = audio_entry[0] if audio_entry is not None else None
    segments = _partition_segments(
        video_track,
        audio_track,
        target_seconds=_DEFAULT_SEGMENT_SECONDS,
    )
    if not segments:
        return None

    return Mp4HourlyIndex(
        path=path,
        file_size=file_size,
        mtime_ns=mtime_ns,
        init_segment=init_segment,
        video=video_track,
        audio=audio_track,
        segments=segments,
    )


def get_hourly_fmp4_index(path: str) -> Mp4HourlyIndex | None:
    """Return cached ``Mp4HourlyIndex`` or ``None`` if unsupported."""
    try:
        st = os.stat(path)
    except OSError:
        return None

    cache_key = (path, st.st_size, st.st_mtime_ns)
    with _INDEX_CACHE_LOCK:
        if cache_key in _INDEX_CACHE:
            _INDEX_CACHE.move_to_end(cache_key)
            return _INDEX_CACHE[cache_key]

    try:
        index = _build_hourly_fmp4_index(path, st.st_size, st.st_mtime_ns)
    except Exception:  # pylint: disable=broad-except
        LOGGER.debug(
            "Failed to index progressive MP4 %s for virtual fMP4", path, exc_info=True
        )
        index = None

    with _INDEX_CACHE_LOCK:
        _INDEX_CACHE[cache_key] = index
        while len(_INDEX_CACHE) > _MAX_CACHED_INDEXES:
            _INDEX_CACHE.popitem(last=False)

    return index


def _read_sample_range(
    fh: BinaryIO,
    offsets: array,
    sizes: array,
    start_idx: int,
    end_idx: int,
) -> bytearray:
    """Read ``[start_idx, end_idx)`` sample payloads coalescing contiguous spans."""
    if end_idx <= start_idx:
        return bytearray()
    total_bytes = sum(sizes[start_idx:end_idx])
    out = bytearray(total_bytes)
    write_pos = 0

    span_start = offsets[start_idx]
    span_len = sizes[start_idx]

    for idx in range(start_idx + 1, end_idx):
        cur_off = offsets[idx]
        cur_len = sizes[idx]
        if cur_off == span_start + span_len:
            span_len += cur_len
        else:
            fh.seek(span_start)
            chunk = fh.read(span_len)
            if len(chunk) != span_len:
                raise OSError("Unexpected EOF reading progressive MP4 sample span")
            out[write_pos : write_pos + span_len] = chunk
            write_pos += span_len
            span_start = cur_off
            span_len = cur_len

    fh.seek(span_start)
    chunk = fh.read(span_len)
    if len(chunk) != span_len:
        raise OSError("Unexpected EOF reading final progressive MP4 sample span")
    out[write_pos : write_pos + span_len] = chunk
    return out


def _build_traf(
    track: _TrackSampleTable,
    start_idx: int,
    end_idx: int,
    *,
    is_video: bool,
    data_offset: int,
) -> bytes:
    """Build a single ``traf`` box with ``tfhd``, ``tfdt`` (v1), and ``trun``."""
    tfhd = _full_box(
        b"tfhd",
        0,
        _TFHD_DEFAULT_BASE_IS_MOOF,
        struct.pack(">I", track.track_id),
    )
    base_dts = track.dts_starts[start_idx] + track.timeline_offset_ticks
    tfdt = _full_box(b"tfdt", 1, 0, struct.pack(">Q", base_dts))

    sample_count = end_idx - start_idx
    use_cts = track.cts_offsets is not None
    trun_flags = (
        _TRUN_DATA_OFFSET_PRESENT
        | _TRUN_SAMPLE_DURATION_PRESENT
        | _TRUN_SAMPLE_SIZE_PRESENT
        | _TRUN_SAMPLE_FLAGS_PRESENT
        | (_TRUN_SAMPLE_CTS_OFFSET_PRESENT if use_cts else 0)
    )
    trun_version = 1 if use_cts else 0

    parts = [struct.pack(">Ii", sample_count, data_offset)]
    durations = track.durations
    sizes = track.sizes
    cts_offsets = track.cts_offsets
    sync_set = track.sync_sample_set

    if is_video:
        if use_cts and cts_offsets is not None:
            for idx in range(start_idx, end_idx):
                s_flag = (
                    _VIDEO_SYNC_SAMPLE_FLAG
                    if idx in sync_set
                    else _VIDEO_NON_SYNC_SAMPLE_FLAG
                )
                parts.append(
                    struct.pack(
                        ">IIIi",
                        durations[idx],
                        sizes[idx],
                        s_flag,
                        cts_offsets[idx],
                    )
                )
        else:
            for idx in range(start_idx, end_idx):
                s_flag = (
                    _VIDEO_SYNC_SAMPLE_FLAG
                    if idx in sync_set
                    else _VIDEO_NON_SYNC_SAMPLE_FLAG
                )
                parts.append(struct.pack(">III", durations[idx], sizes[idx], s_flag))
    else:
        for idx in range(start_idx, end_idx):
            parts.append(
                struct.pack(
                    ">III",
                    durations[idx],
                    sizes[idx],
                    _AUDIO_SYNC_SAMPLE_FLAG,
                )
            )

    trun = _full_box(b"trun", trun_version, trun_flags, b"".join(parts))
    return _box(b"traf", tfhd + tfdt + trun)


def render_virtual_segment(index: Mp4HourlyIndex, seq: int) -> bytes | None:
    """Render one virtual fMP4 media segment ``[styp + moof + mdat]``."""
    if seq < 0 or seq >= len(index.segments):
        return None
    spec = index.segments[seq]

    with open(index.path, "rb") as fh:
        video_bytes = _read_sample_range(
            fh,
            index.video.offsets,
            index.video.sizes,
            spec.v_start,
            spec.v_end,
        )
        audio_bytes = (
            _read_sample_range(
                fh,
                index.audio.offsets,
                index.audio.sizes,
                spec.a_start,
                spec.a_end,
            )
            if index.audio is not None and spec.a_end > spec.a_start
            else bytearray()
        )

    mfhd = _full_box(b"mfhd", 0, 0, struct.pack(">I", spec.seq + 1))

    # Build once with data_offset=0 to obtain exact moof byte length
    has_audio = index.audio is not None and spec.a_end > spec.a_start
    placeholder_video_traf = _build_traf(
        index.video, spec.v_start, spec.v_end, is_video=True, data_offset=0
    )
    placeholder_audio_traf = (
        _build_traf(
            index.audio,  # type: ignore[arg-type]
            spec.a_start,
            spec.a_end,
            is_video=False,
            data_offset=0,
        )
        if has_audio
        else b""
    )
    moof_len = 8 + len(mfhd) + len(placeholder_video_traf) + len(placeholder_audio_traf)

    video_data_offset = moof_len + 8
    video_traf = _build_traf(
        index.video,
        spec.v_start,
        spec.v_end,
        is_video=True,
        data_offset=video_data_offset,
    )
    if has_audio and index.audio is not None:
        audio_data_offset = video_data_offset + len(video_bytes)
        audio_traf = _build_traf(
            index.audio,
            spec.a_start,
            spec.a_end,
            is_video=False,
            data_offset=audio_data_offset,
        )
    else:
        audio_traf = b""

    moof = _box(b"moof", mfhd + video_traf + audio_traf)
    styp = _box(b"styp", b"msdh\x00\x00\x00\x00msdhmsix")
    mdat_len = 8 + len(video_bytes) + len(audio_bytes)
    mdat_hdr = struct.pack(">I4s", mdat_len, b"mdat")

    out = bytearray(len(styp) + len(moof) + mdat_len)
    pos = 0
    out[pos : pos + len(styp)] = styp
    pos += len(styp)
    out[pos : pos + len(moof)] = moof
    pos += len(moof)
    out[pos : pos + 8] = mdat_hdr
    pos += 8
    out[pos : pos + len(video_bytes)] = video_bytes
    pos += len(video_bytes)
    if audio_bytes:
        out[pos : pos + len(audio_bytes)] = audio_bytes
    return bytes(out)
