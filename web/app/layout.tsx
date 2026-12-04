import type { ReactNode } from "react";

export const metadata = {
  title: "Voice desk",
  description: "TPA desk microphone stream",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body style={{ fontFamily: "system-ui, sans-serif", margin: "2rem", maxWidth: "36rem", lineHeight: 1.4 }}>
        {children}
      </body>
    </html>
  );
}
