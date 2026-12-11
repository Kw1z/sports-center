import { useEffect, useState } from "react";
import {
  Alert,
  Box,
  Button,
  LinearProgress,
  Stack,
  Typography,
} from "@mui/material";
import { MediaImage } from "./MediaImage";
import { mediaRequest } from "../api/media";

type Props = {
  label: string;
  currentUrl?: string | null;
  endpoint?: string;
  onSaved?: (url: string | null) => void;
  onFile?: (file: File | null) => void;
  field?: "photo_url" | "image_url";
  disabled?: boolean;
};
export function ImageUpload({
  label,
  currentUrl,
  endpoint,
  onSaved,
  onFile,
  field = "photo_url",
  disabled = false,
}: Props) {
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<string>();
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(
    () => () => {
      if (preview) URL.revokeObjectURL(preview);
    },
    [preview],
  );
  function choose(candidate?: File) {
    setError("");
    setSuccess("");
    if (!candidate) return;
    if (!["image/jpeg", "image/png", "image/webp"].includes(candidate.type)) {
      setError("Разрешены только JPG, PNG и WebP");
      return;
    }
    if (candidate.size > 5 * 1024 * 1024) {
      setError("Максимальный размер — 5 МБ");
      return;
    }
    setFile(candidate);
    setPreview(URL.createObjectURL(candidate));
    onFile?.(candidate);
  }
  function clear() {
    setFile(null);
    setPreview(undefined);
    onFile?.(null);
    setSuccess("");
  }
  async function save(remove = false) {
    if (!endpoint) return;
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      const value = await mediaRequest<Record<string, string | null>>(
        endpoint,
        remove ? "DELETE" : "POST",
        file,
      );
      onSaved?.(value[field]);
      clear();
      setSuccess(remove ? "Изображение удалено" : "Изображение сохранено");
    } catch (e) {
      setError(
        e instanceof Error ? e.message : "Не удалось сохранить изображение",
      );
    } finally {
      setBusy(false);
    }
  }
  return (
    <Box
      aria-label={label}
      onDragOver={(e) => e.preventDefault()}
      onDrop={(e) => {
        e.preventDefault();
        if (!busy && !disabled) choose(e.dataTransfer.files[0]);
      }}
      sx={{
        border: "1px dashed #9BBCE7",
        borderRadius: 2,
        p: 2,
        my: 2,
        bgcolor: "#F4F8FE",
      }}
    >
      <Typography variant="subtitle1">{label}</Typography>
      <MediaImage
        src={file ? preview : currentUrl}
        alt={`Предпросмотр: ${label}`}
        sx={{
          width: 120,
          height: 120,
          objectFit: "cover",
          borderRadius: 2,
          my: 1,
        }}
      />
      <Typography variant="body2">
        Перетащите изображение или выберите файл. JPG/PNG/WebP, до 5 МБ, до 6000
        px и 16 Мп.
      </Typography>
      {file && <Typography>{file.name}</Typography>}
      <Stack direction="row" sx={{ flexWrap: "wrap", gap: 1, mt: 1 }}>
        <Button component="label" disabled={busy || disabled}>
          {file || currentUrl ? "Заменить изображение" : "Выбрать изображение"}
          <input
            aria-label={label}
            type="file"
            accept="image/jpeg,image/png,image/webp"
            hidden
            onChange={(e) => {
              choose(e.target.files?.[0]);
              e.target.value = "";
            }}
          />
        </Button>
        {file && (
          <Button disabled={busy || disabled} onClick={clear}>
            Убрать выбранное фото
          </Button>
        )}
        {endpoint && file && (
          <Button disabled={busy || disabled} onClick={() => void save()}>
            Сохранить изображение
          </Button>
        )}
        {endpoint && currentUrl && (
          <Button
            color="error"
            disabled={busy || disabled}
            onClick={() => void save(true)}
          >
            Удалить изображение
          </Button>
        )}
      </Stack>
      {!endpoint && file && (
        <Typography role="status">
          Изображение будет сохранено вместе с формой
        </Typography>
      )}
      {busy && <LinearProgress aria-label="Загрузка изображения" />}
      {error && <Alert severity="error">{error}</Alert>}
      {success && <Alert severity="success">{success}</Alert>}
    </Box>
  );
}
