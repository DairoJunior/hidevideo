"use client";

/**
 * The frame every signed-in screen sits in: one nav, one footer, one column.
 *
 * It exists because the alternative is the app bar repeated in five files,
 * which is what this replaces. Screens render their own content and nothing
 * about their own chrome.
 */

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { api } from "@/lib/api";
import { useSession } from "@/lib/session";
import { AvatarMenu } from "./AvatarMenu";
import { ThemeSwitcher } from "./ThemeSwitcher";

const SIGN_OUT_PATH =
  "M120,216a8,8,0,0,1-8,8H48a16,16,0,0,1-16-16V48A16,16,0,0,1,48,32h64a8,8,0,0,1,0,16H48V208h64A8,8,0,0,1,120,216Zm109.66-93.66-40-40a8,8,0,0,0-11.32,11.32L204.69,120H112a8,8,0,0,0,0,16h92.69l-26.35,26.34a8,8,0,0,0,11.32,11.32l40-40A8,8,0,0,0,229.66,122.34Z";

export function AppShell({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const { user, setUser } = useSession();

  /**
   * `trailingSlash` is on, so every route ends in a slash; comparing the raw
   * value would leave `aria-current` off on every page.
   */
  const isHere = (href: string) => pathname === href || pathname === href.replace(/\/$/, "");

  async function signOut() {
    try {
      await api.logout();
    } catch {
      // The cookie may already be gone. Either way this session is over here.
    }
    setUser(null);
    router.replace("/login/");
  }

  return (
    <div className="shell">
      {/*
        The first thing a keyboard reaches on every screen. The nav is short,
        but a person who tabs through it on all seven screens tabs through it
        seven times.
      */}
      <a className="skip-link" href="#conteudo">
        Pular para o conteúdo
      </a>

      <nav className="nav" aria-label="Principal">
        {/*
          Anchors rather than buttons: navigation that a middle click, a
          new-tab gesture and a screen reader all recognise as navigation —
          and `aria-current` is what says which of them you are standing on.
        */}
        {/*
          The brand goes home, but it is not one of the nav's items: two
          `aria-current="page"` on the same bar tells a screen reader the
          person is standing in two places.
        */}
        <Link className="nav-brand" href="/">
          Hide Video
        </Link>

        <Link href="/" aria-current={isHere("/") ? "page" : undefined}>
          Início
        </Link>

        {/*
          Offered only to an admin. Not the access control — the API refuses
          every route behind it with 403 — but there is no reason to show a
          regular user a door that does not open.
        */}
        {user?.role === "admin" ? (
          <Link href="/admin/" aria-current={isHere("/admin/") ? "page" : undefined}>
            Painel Admin
          </Link>
        ) : null}

        <ThemeSwitcher />

        <button type="button" className="btn btn-ghost btn-icon" aria-label="Sair" title="Sair" onClick={() => void signOut()}>
          <svg width="18" height="18" viewBox="0 0 256 256" fill="currentColor" aria-hidden="true">
            <path d={SIGN_OUT_PATH} />
          </svg>
        </button>

        {user ? <AvatarMenu username={user.username} /> : null}
      </nav>

      <main id="conteudo">{children}</main>

      <footer className="site-footer">
        <div className="stack">
          <span className="nav-brand brand">Hide Video</span>
          {/*
            Diz o que o produto faz para quem paga por ele. A frase anterior
            se descrevia como ferramenta educacional de pesquisa e nomeava
            duas técnicas — vocabulário que o servidor mantém fora da
            superfície do usuário comum, e que contradizia o posicionamento
            do produto.
          */}
          <span className="blurb">
            Prepara criativos para publicação em Meta, TikTok e Google Ads.
            Processamento local por padrão; arquivos na nuvem apagados após 24 h.
          </span>
        </div>
        {/*
          The design's footer carries four links — documentação, privacidade,
          termos, suporte — against href="#". None of those pages exists in
          this export, and four 404s are worse than none, so only the version
          marker ships until there are real destinations to point at.
        */}
        <div className="links">
          <span className="num">v2.0 · 2026</span>
        </div>
      </footer>
    </div>
  );
}
