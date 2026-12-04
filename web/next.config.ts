import fs from "fs";
import type { NextConfig } from "next";
import path from "path";

function voiceWsUrl(): string {
  if (process.env.NEXT_PUBLIC_VOICE_WS_URL) return process.env.NEXT_PUBLIC_VOICE_WS_URL;
  const file = path.resolve(process.cwd(), "..", ".env");
  if (!fs.existsSync(file)) return "";
  for (const line of fs.readFileSync(file, "utf8").split("\n")) {
    const trimmed = line.trim();
    if (!trimmed || trimmed.startsWith("#") || !trimmed.includes("=")) continue;
    const eq = trimmed.indexOf("=");
    if (trimmed.slice(0, eq).trim() !== "NEXT_PUBLIC_VOICE_WS_URL") continue;
    let value = trimmed.slice(eq + 1).trim();
    if (value.length >= 2 && (value[0] === '"' || value[0] === "'") && value[0] === value[value.length - 1]) {
      value = value.slice(1, -1);
    }
    return value;
  }
  return "";
}

const nextConfig: NextConfig = {
  reactStrictMode: true,
  env: {
    NEXT_PUBLIC_VOICE_WS_URL: voiceWsUrl(),
  },
};

export default nextConfig;
