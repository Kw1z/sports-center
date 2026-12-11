export async function mediaRequest<T>(
  path: string,
  method: "POST" | "DELETE",
  file?: File | null,
  data?: unknown,
): Promise<T> {
  const form = new FormData();
  if (file) form.append("photo", file);
  if (data !== undefined) form.append("data", JSON.stringify(data));
  let response: Response;
  try {
    response = await fetch(`${import.meta.env.VITE_API_URL || "/api"}${path}`, {
      method,
      headers: {
        Authorization: `Bearer ${sessionStorage.getItem("bluepulse_token") ?? ""}`,
      },
      ...(method === "POST" ? { body: form } : {}),
    });
  } catch {
    throw new Error("Не удалось подключиться к серверу");
  }
  const result = await response.json().catch(() => ({}));
  if (!response.ok)
    throw new Error(
      typeof result.detail === "string"
        ? result.detail
        : "Не удалось сохранить изображение",
    );
  return result;
}
