import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Verificador Institucional d'Andorra · BOPA, Consell General i Estadística",
  description:
    "Sistema de verificació de fets i rigor institucional ancorat exclusivament als corpus oficials del Principat d'Andorra amb contrast adversari i Dret Planer.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="ca">
      <body>{children}</body>
    </html>
  );
}
