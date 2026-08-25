"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { api, type ModuleId } from "@/lib/api";
import { useSession } from "@/lib/session";

/** The modules, in the order the product presents them. */
const MODULES: { id: ModuleId; name: string; summary: string }[] = [
  { id: "hide_video_1", name: "Hide Video 1", summary: "Perturbação adversarial" },
  { id: "hide_video_2", name: "Hide Video 2", summary: "Esteganografia LSB" },
  { id: "hide_video_3", name: "Hide Video 3", summary: "Áudio e OCR" },
  { id: "hide_video_4", name: "Hide Video 4", summary: "Ataque adversarial de ASR" },
  { id: "hide_video_5", name: "Hide Video 5", summary: "Defesa combinada" },
  { id: "hide_image_1", name: "Hide Image 1", summary: "Perturbação adversarial" },
  { id: "hide_image_2", name: "Hide Image 2", summary: "Ataques combinados" },
];

export default function HomePage() {
  const router = useRouter();
  const { user, setUser } = useSession();

  useEffect(() => {
    // undefined means the first /me is still in flight; only a definite null
    // is a reason to send someone to the login screen.
    if (user === null) router.replace("/login/");
  }, [user, router]);

  if (user === undefined) {
    return (
      <div className="centered">
        <p className="notice">Carregando…</p>
      </div>
    );
  }
  if (user === null) return null;

  // The API decides this too — nothing stops a request being made directly —
  // so this is only about not offering what would be refused.
  const available = MODULES.filter((module) => user.allowed_modules.includes(module.id));

  return (
    <>
      <header className="appbar">
        <strong>HideVideo</strong>
        <span className="who">
          {user.username}
          {user.role === "admin" ? " · admin" : ""}
        </span>
        <button className="link" type="button" onClick={() => router.push("/upload/")}>
          Enviar arquivo
        </button>
        <button className="link" type="button" onClick={() => router.push("/process/")}>
          Processar
        </button>
        {/*
          Offered only to an admin. Not the access control — the API refuses
          every route behind it with a 403 — but there is no reason to show a
          regular user a door that does not open.
        */}
        {user.role === "admin" && (
          <button className="link" type="button" onClick={() => router.push("/admin/")}>
            Administração
          </button>
        )}
        <button
          className="link"
          type="button"
          onClick={async () => {
            // Clear the local view first: even if the call fails the cookie is
            // being discarded, and leaving the app looking signed-in would be
            // a lie.
            setUser(null);
            try {
              await api.logout();
            } finally {
              router.replace("/login/");
            }
          }}
        >
          Sair
        </button>
      </header>

      <main className="page">
        <h2>Módulos</h2>
        {available.length === 0 ? (
          <p className="notice">
            Nenhum módulo liberado para esta conta. Fale com um administrador.
          </p>
        ) : (
          <div className="module-grid">
            {available.map((module) => (
              <article className="module" key={module.id}>
                <h3>{module.name}</h3>
                <p>{module.summary}</p>
              </article>
            ))}
          </div>
        )}
      </main>
    </>
  );
}
