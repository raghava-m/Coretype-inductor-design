import type { ReactNode } from "react";
import "./desk.css";

export const metadata = {
  title: "Voice desk",
  description: "TPA desk microphone stream",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body className="desk-body">
        {children}
      </body>
    </html>
  );
}
