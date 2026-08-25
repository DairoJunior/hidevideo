import type { Metadata } from "next";
import type { ReactNode } from "react";

import { bodyFont, displayFont, monoFont } from "./fonts";
import "./globals.css";

export const metadata: Metadata = {
  title: "HideVideo — Proteção de mídia",
  description: "Prepare vídeos e imagens para distribuição com controle e privacidade.",
};

export default function RootLayout({ children }: Readonly<{ children: ReactNode }>) {
  return (
    <html lang="pt-BR" className={`${displayFont.variable} ${bodyFont.variable} ${monoFont.variable}`}>
      <body>{children}</body>
    </html>
  );
}
