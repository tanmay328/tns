import IconButton, { IconButtonProps } from "@mui/material/IconButton";
import { UseMutationResult } from "@tanstack/react-query";
import * as React from "react";

import * as types from "lib/types";

interface MutationIconButtonProps<T, TData = types.APISuccessResponse>
  extends IconButtonProps {
  mutation: UseMutationResult<TData, types.APIErrorResponse, T>;
}

function MutationIconButtonInner<T, TData = types.APISuccessResponse>(
  props: MutationIconButtonProps<T, TData>,
  ref: React.ForwardedRef<any>,
) {
  const { mutation, sx, disabled, color: colorProp, ...forwardedProps } = props;

  const newProps = {
    ...forwardedProps,
    sx: {
      ...sx,
      transition: "color .5s ease",
      WebkitTransition: "color .5s ease",
      MozTransition: "color .5s ease",
    },
  };

  const [color, setColor] = React.useState<IconButtonProps["color"]>(
    colorProp || "default",
  );

  React.useEffect(() => {
    let timer: NodeJS.Timeout | null = null;
    if (mutation.isError) {
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setColor("error");
      timer = setTimeout(() => {
        setColor(colorProp || "default");
      }, 5000);
    } else if (!mutation.isError && colorProp) {
      setColor(colorProp);
    }
    return () => {
      if (timer) {
        clearTimeout(timer);
      }
    };
  }, [mutation.isError, colorProp]);

  return (
    <div>
      <IconButton
        // eslint-disable-next-line react/jsx-props-no-spreading
        {...newProps}
        ref={ref}
        color={color}
        disabled={mutation.isPending || disabled}
      />
    </div>
  );
}

const MutationIconButton = React.forwardRef(MutationIconButtonInner) as <
  T,
  TData = types.APISuccessResponse,
>(
  p: MutationIconButtonProps<T, TData> & { ref?: React.Ref<HTMLDivElement> },
) => React.ReactElement<any>;

export default MutationIconButton;
