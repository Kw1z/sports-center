import { ImageUpload } from "../../../shared/ui/ImageUpload";
import { useState, type FormEvent } from "react";
import {
  Alert,
  Button,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  Stack,
  TextField,
} from "@mui/material";
import { apiRequest } from "../../../shared/api/auth";
import type { AdminService } from "../../../shared/api/admin";

const headers = () => ({
  Authorization: `Bearer ${sessionStorage.getItem("bluepulse_token") ?? ""}`,
});
const errorMessage = (e: unknown) =>
  e instanceof Error ? e.message : "Операция не выполнена";

export function AdminDeleteButton({
  resource,
  id,
  name,
  onDeleted,
}: {
  resource: "services" | "rooms" | "staff";
  id: number;
  name: string;
  onDeleted: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function remove() {
    setBusy(true);
    setError("");
    try {
      await apiRequest<void>(`/admin/${resource}/${id}`, {
        method: "DELETE",
        headers: headers(),
      });
      setOpen(false);
      onDeleted();
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <Button
        color="error"
        aria-label={`Удалить ${name}`}
        onClick={() => {
          setError("");
          setOpen(true);
        }}
      >
        Удалить
      </Button>
      <Dialog open={open} onClose={busy ? undefined : () => setOpen(false)}>
        <DialogTitle>Удалить «{name}»?</DialogTitle>
        <DialogContent>
          Связанные с расписанием и записями объекты защищены от удаления
          сервером.{error && <Alert severity="error">{error}</Alert>}
        </DialogContent>
        <DialogActions>
          <Button disabled={busy} onClick={() => setOpen(false)}>
            Отмена
          </Button>
          <Button color="error" disabled={busy} onClick={() => void remove()}>
            Подтвердить удаление
          </Button>
        </DialogActions>
      </Dialog>
    </>
  );
}

export function AdminServiceActions({
  service,
  onUpdated,
  onDeleted,
}: {
  service: AdminService;
  onUpdated: (s: AdminService) => void;
  onDeleted: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState(service.name);
  const [description, setDescription] = useState(service.description ?? "");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function save(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      onUpdated(
        await apiRequest<AdminService>(`/admin/services/${service.id}`, {
          method: "PATCH",
          headers: headers(),
          body: JSON.stringify({ name, description: description || null }),
        }),
      );
      setOpen(false);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }
  async function toggle() {
    setBusy(true);
    setError("");
    try {
      onUpdated(
        await apiRequest<AdminService>(`/admin/services/${service.id}/status`, {
          method: "PATCH",
          headers: headers(),
          body: JSON.stringify({ is_active: !service.is_active }),
        }),
      );
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }
  const openEditor = () => {
    setName(service.name);
    setDescription(service.description ?? "");
    setError("");
    setOpen(true);
  };
  return (
    <>
      <Button onClick={openEditor}>Описание</Button>
      <Button onClick={openEditor}>Изображение</Button>
      <Button disabled={busy} onClick={() => void toggle()}>
        {service.is_active ? "Отключить" : "Включить"}
      </Button>
      <AdminDeleteButton
        resource="services"
        id={service.id}
        name={service.name}
        onDeleted={onDeleted}
      />
      {error && !open && <Alert severity="error">{error}</Alert>}
      <Dialog
        open={open}
        onClose={busy ? undefined : () => setOpen(false)}
        fullWidth
      >
        <DialogTitle>Описание услуги</DialogTitle>
        <DialogContent>
          <Stack
            component="form"
            id={`service-details-${service.id}`}
            onSubmit={save}
            spacing={2}
            sx={{ pt: 1 }}
          >
            <TextField
              required
              label="Название услуги"
              value={name}
              onChange={(e) => setName(e.target.value)}
              slotProps={{ htmlInput: { maxLength: 100 } }}
            />
            <ImageUpload
              label="Изображение услуги"
              currentUrl={service.image_url}
              endpoint={`/admin/services/${service.id}/image`}
              field="image_url"
              onSaved={(url) => onUpdated({ ...service, image_url: url })}
            />
            <TextField
              multiline
              label="Описание услуги"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />
            {error && <Alert severity="error">{error}</Alert>}
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button disabled={busy} onClick={() => setOpen(false)}>
            Отмена
          </Button>
          <Button
            disabled={busy}
            type="submit"
            form={`service-details-${service.id}`}
          >
            Сохранить описание
          </Button>
        </DialogActions>
      </Dialog>
    </>
  );
}
