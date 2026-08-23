import { IBM_Plex_Mono, Inter, Manrope } from "next/font/google";

export const displayFont = Manrope({
  subsets: ["latin"],
  display: "swap",
  variable: "--font-display",
});

export const bodyFont = Inter({
  subsets: ["latin"],
  display: "swap",
  variable: "--font-body",
});

export const monoFont = IBM_Plex_Mono({
  subsets: ["latin"],
  display: "swap",
  variable: "--font-mono",
  weight: ["400", "500", "600"],
});
