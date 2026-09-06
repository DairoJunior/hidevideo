"use client";

/**
 * The account button and its avatar picker.
 *
 * Local to the browser, deliberately: there is no avatar column on the account
 * and no endpoint that would carry one, so a colour or a photo chosen here is
 * stored under this origin and does not follow the person to another device.
 * That is the design's own behaviour, and it is worth knowing rather than
 * discovering — if it should persist, it needs a column and a route first.
 *
 * The photo never leaves the browser: it is read with FileReader into a data
 * URL and written to localStorage, so nothing is uploaded.
 */

import { useEffect, useRef, useState } from "react";

const TONE_KEY = "hidevideo.app.avatar.tone";
const PHOTO_KEY = "hidevideo.app.avatar.photo";

/** The six swatches, named for the tokens they paint from. */
const TONES = ["blurple", "indigo", "slate", "graphite", "lilac", "mist"] as const;
type Tone = (typeof TONES)[number];

const TONE_LABELS: Record<Tone, string> = {
  blurple: "Roxo",
  indigo: "Índigo",
  slate: "Ardósia",
  graphite: "Grafite",
  lilac: "Lilás",
  mist: "Névoa",
};

function read(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function write(key: string, value: string | null): void {
  try {
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, value);
  } catch {
    // Blocked site data: the choice applies to this view and is not kept.
  }
}

export function AvatarMenu({ username }: { username: string }) {
  const [open, setOpen] = useState(false);
  const [tone, setTone] = useState<Tone>("blurple");
  const [photo, setPhoto] = useState<string | null>(null);
  const container = useRef<HTMLDivElement>(null);

  // Read after mount for the same reason the theme does: nothing is stored on
  // the server, so rendering it during SSR would not match.
  useEffect(() => {
    const stored = read(TONE_KEY);
    if (stored !== null && (TONES as readonly string[]).includes(stored)) setTone(stored as Tone);
    setPhoto(read(PHOTO_KEY));
  }, []);

  // Close on an outside click or Escape — a popover that can only be dismissed
  // by pressing its own trigger again is a trap on a touch screen.
  useEffect(() => {
    if (!open) return;

    function onPointerDown(event: PointerEvent) {
      if (!container.current?.contains(event.target as Node)) setOpen(false);
    }
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") setOpen(false);
    }

    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  function chooseTone(next: Tone) {
    setTone(next);
    write(TONE_KEY, next);
  }

  function choosePhoto(event: React.ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      const result = typeof reader.result === "string" ? reader.result : null;
      if (result === null) return;
      setPhoto(result);
      write(PHOTO_KEY, result);
      setOpen(false);
    };
    reader.readAsDataURL(file);
  }

  function removePhoto() {
    setPhoto(null);
    write(PHOTO_KEY, null);
  }

  const initial = username.slice(0, 1).toUpperCase();

  return (
    <div className="hv-account" ref={container}>
      <button
        type="button"
        className="hv-account-trigger"
        aria-expanded={open}
        aria-label="Alterar avatar"
        onClick={() => setOpen((current) => !current)}
      >
        <span className="hv-account-name">{username}</span>
        <span className="hv-avatar" data-tone={photo === null ? tone : undefined}>
          {photo === null ? initial : <img src={photo} alt="" />}
        </span>
      </button>

      {open ? (
        <div className="card elev-sm hv-account-menu" role="dialog" aria-label="Avatar">
          <div>
            <div className="card-kicker">Avatar</div>
            <p className="field-hint">Envie uma foto ou escolha uma cor. Fica só neste navegador.</p>
          </div>

          <label className="btn btn-secondary">
            Enviar foto
            <input className="file-input" type="file" accept="image/*" onChange={choosePhoto} />
          </label>

          <div className="hv-swatch-grid">
            {TONES.map((value) => (
              <button
                key={value}
                type="button"
                className="hv-swatch"
                data-tone={value}
                aria-pressed={photo === null && tone === value}
                aria-label={TONE_LABELS[value]}
                onClick={() => chooseTone(value)}
              />
            ))}
          </div>

          {photo === null ? null : (
            <button type="button" className="btn btn-ghost" onClick={removePhoto}>
              Remover foto
            </button>
          )}
        </div>
      ) : null}
    </div>
  );
}
