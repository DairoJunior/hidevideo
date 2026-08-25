import { ApiError } from "./contracts";

const fallbackMessage = "Não foi possível concluir a solicitação.";
export async function apiRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(path, { ...init, credentials: "include", headers: { Accept: "application/json", ...init.headers } });
  const isJson = response.headers.get("content-type")?.includes("application/json");
  const payload = isJson ? await response.json() : null;
  if (!response.ok) {
    const detail = payload?.detail;
    const structured = detail && typeof detail === "object" && !Array.isArray(detail) ? detail : null;
    throw new ApiError({ status: response.status, code: structured?.code, message: typeof structured?.message === "string" ? structured.message : typeof detail === "string" ? detail : fallbackMessage, action: typeof structured?.action === "string" ? structured.action : undefined, field: typeof structured?.field === "string" ? structured.field : undefined });
  }
  return payload as T;
}
