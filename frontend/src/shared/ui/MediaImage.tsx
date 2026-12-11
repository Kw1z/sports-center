import { Box, type SxProps, type Theme } from "@mui/material";
import { useState } from "react";

export function MediaImage({
  src,
  alt,
  sx,
}: {
  src?: string | null;
  alt: string;
  sx?: SxProps<Theme>;
}) {
  const [failed, setFailed] = useState<string>();
  return (
    <Box
      component="img"
      src={src && failed !== src ? src : "/images/media-placeholder.svg"}
      alt={alt}
      onError={() => {
        if (src) setFailed(src);
      }}
      sx={sx}
    />
  );
}
