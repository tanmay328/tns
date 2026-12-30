"""GStreamer configuration specials."""

# schema_serializer looks for custom_convert in the config module of a component
from tns.components.storage.config import custom_convert

__all__ = ("custom_convert",)
