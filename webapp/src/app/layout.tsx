import type { Metadata, Viewport } from "next";
import { Inter } from "next/font/google";
import { SessionProvider } from "@/components/SessionProvider";
import "./globals.css";

/**
 * Self-hosted rather than linked.
 *
 * The design system's own stylesheet pulls Inter from Google Fonts with an
 * @import; `style-src 'self'` and `font-src 'self'` both refuse that, so the
 * build downloads the faces and serves them from this origin instead. The
 * variable is what globals.css reads for --font-body and --font-heading.
 */
const inter = Inter({
  subsets: ["latin"],
  display: "swap",
  variable: "--font-inter",
});

export const metadata: Metadata = {
  /*
   * No `title` here, on purpose.
   *
   * Each screen names itself through `useDocumentTitle`, and a title in this
   * object is not a fallback for that — it is a competing writer. Next renders
   * metadata as a React `<title>`, and reconciling it on hydration puts its
   * value back after the page's own effect has run: with both in place every
   * route showed "HideVideo" and nothing else, on every load.
   *
   * The cost is the moment before hydration, when the tab shows the address
   * instead of a name. That is a fair trade for a title that is right for the
   * minutes that follow — this is a signed-in app behind `noindex`, so the
   * first frame of a tab is nobody's reading experience. Next's built-in
   * not-found page carries its own title and is unaffected.
   */
  description: "Proteção adversarial para vídeos e imagens.",
  // Nothing here should be indexed: every page is behind a session.
  robots: { index: false, follow: false },
};

export const viewport: Viewport = {
  // One per scheme, so the browser chrome matches whichever ground is painted.
  themeColor: [
    { media: "(prefers-color-scheme: dark)", color: "#161826" },
    { media: "(prefers-color-scheme: light)", color: "#f3f5fe" },
  ],
  width: "device-width",
  initialScale: 1,
  // The page paints into the notch's row instead of being letterboxed beside
  // it; `--gutter-start` / `--gutter-end` in globals.css keep the content out
  // of the cut-out itself.
  viewportFit: "cover",
};

/**
 * Apply the stored theme before the first paint.
 *
 * It has to run inline and synchronously: React mounting a moment later would
 * repaint a light page dark, which is the flash this exists to prevent. The
 * CSP allows it because `scripts/emit-headers.mjs` hashes every inline script
 * it finds in the built HTML and names those hashes in `script-src` — so this
 * is covered automatically, and stops being covered the moment it changes,
 * which is the intended failure.
 *
 * Wrapped in try/catch because reading localStorage throws outright in a
 * browser set to block site data, and a theme is not worth a blank page.
 */
const themeBootstrap = `try{var t=localStorage.getItem("hidevideo.app.theme");if(t==="light"||t==="dark")document.documentElement.setAttribute("data-theme",t)}catch(e){}`;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="pt-BR" className={inter.variable}>
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeBootstrap }} />
      </head>
      <body>
        <SessionProvider>{children}</SessionProvider>
      </body>
    </html>
  );
}
