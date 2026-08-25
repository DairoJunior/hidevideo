import type { MediaKind, UploadItem } from "./types";

export function uploadFile(file: File, mediaKind: MediaKind, onProgress: (progress: number) => void = () => {}): Promise<UploadItem> {
  return new Promise((resolve, reject) => {
    const form = new FormData(); form.append("file", file);
    const xhr = new XMLHttpRequest();
    xhr.open("POST", mediaKind === "image" ? "/api/upload-image" : "/api/upload"); xhr.withCredentials = true;
    xhr.upload.onprogress = (event) => { if (event.lengthComputable) onProgress(Math.round((event.loaded / event.total) * 100)); };
    xhr.onerror = () => reject(new Error("Não foi possível enviar o arquivo."));
    xhr.onload = () => { let body: Record<string, unknown> = {}; try { body = JSON.parse(xhr.responseText); } catch { /* normalized below */ } if (xhr.status < 200 || xhr.status >= 300 || typeof body.video_id !== "string") { const detail = body.detail; const message = typeof detail === "string" ? detail : typeof detail === "object" && detail && "message" in detail ? String(detail.message) : "Não foi possível enviar o arquivo."; reject(new Error(message)); return; } resolve({ uploadId: body.video_id, name: file.name, mediaKind, size: file.size, status: "uploaded" }); };
    xhr.send(form);
  });
}
