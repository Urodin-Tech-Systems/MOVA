import type { Metadata, Viewport } from "next";

import { SessionProvider } from "@/components/session-provider";

import "./globals.css";

export const metadata: Metadata = {
  title: "MOVA",
  description: "Management & Operations Value Application",
  applicationName: "MOVA",
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  themeColor: "#0f172a",
};

export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>
        <SessionProvider>{children}</SessionProvider>
      </body>
    </html>
  );
}
