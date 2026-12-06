import { loadFont } from "@remotion/google-fonts/Baloo2";
import React from "react";
import { interpolate, spring } from "remotion";

const { fontFamily } = loadFont("normal", { weights: ["800"], subsets: ["latin"] });
const clamp = { extrapolateLeft: "clamp", extrapolateRight: "clamp" } as const;

const TXT: Record<string, [string, string]> = {
  es: ["SUSCRIBIRSE", "SUSCRITO ✓"],
  pt: ["INSCREVER-SE", "INSCRITO ✓"],
  en: ["SUBSCRIBE", "SUBSCRIBED ✓"],
};

// Mano que senala dibujada (un emoji podria salir como un cuadrado en los servidores de GitHub, sin fuente de emojis)
const Mano: React.FC = () => (
  <svg width="120" height="150" viewBox="0 0 120 150">
    <g fill="#ffcf9e" stroke="#7a4a2a" strokeWidth="6" strokeLinejoin="round">
      <rect x="18" y="6" width="30" height="80" rx="15" />
      <rect x="18" y="58" width="90" height="80" rx="30" />
      <rect x="46" y="50" width="26" height="40" rx="13" />
      <rect x="70" y="56" width="26" height="38" rx="13" />
      <ellipse cx="14" cy="96" rx="14" ry="24" transform="rotate(-25 14 96)" />
    </g>
    <rect x="24" y="64" width="20" height="30" fill="#ffcf9e" />
  </svg>
);

// Escena "subscribe" (antes de la despedida): Zibu pide a los padres que se suscriban y una mano pulsa un boton grande.
// Muchos ninos lo ven en la tele y no pulsan nada: 1 suscriptor por cada ~10 h vistas (2026-12-06).
export const SubscribeButton: React.FC<{ lang: string; local: number }> = ({ lang, local }) => {
  const [antes, despues] = TXT[lang] ?? TXT.en;
  const entra = spring({ frame: local - 4, fps: 30, config: { damping: 10, mass: 0.7 } });
  const CLICK = 52;  // fotograma en que la mano pulsa
  const pulsado = local >= CLICK;
  const apretado = interpolate(local, [CLICK - 4, CLICK, CLICK + 6], [1, 0.9, 1], clamp);
  const rebote = pulsado ? 1 + 0.06 * Math.sin(((local - CLICK) / 30) * Math.PI * 2) * Math.exp(-(local - CLICK) / 40) : 1;
  // la mano llega desde abajo a la derecha, pulsa y se queda un poco
  const mx = interpolate(local, [18, CLICK - 4], [520, 150], clamp);
  const my = interpolate(local, [18, CLICK - 4], [260, -40], clamp);
  const manoVis = interpolate(local, [14, 22, CLICK + 30, CLICK + 40], [0, 1, 1, 0], clamp);
  return (
    <div style={{ position: "absolute", top: 90, width: "100%", display: "flex", justifyContent: "center" }}>
      <div style={{ position: "relative", scale: `${entra * apretado * rebote}` }}>
        <div style={{
          display: "flex", alignItems: "center", gap: 26, padding: "26px 64px 26px 44px", borderRadius: 999,
          background: pulsado ? "#e6e6e6" : "#ff0033", color: pulsado ? "#555" : "white", fontFamily, fontWeight: 800,
          fontSize: 92, lineHeight: 1, border: "10px solid white", boxShadow: "0 14px 0 rgba(0,0,0,0.18)",
        }}>
          {!pulsado && (
            <svg width="96" height="70" viewBox="0 0 96 70">
              <rect x="0" y="0" width="96" height="70" rx="20" fill="white" />
              <polygon points="38,18 38,52 66,35" fill="#ff0033" />
            </svg>
          )}
          {pulsado ? despues : antes}
        </div>
        {pulsado && local < CLICK + 24 && (
          <div style={{
            position: "absolute", left: "50%", top: "50%", width: 40, height: 40, borderRadius: 999,
            border: "8px solid #ffd23f", translate: "-50% -50%",
            scale: `${interpolate(local, [CLICK, CLICK + 24], [1, 14], clamp)}`,
            opacity: interpolate(local, [CLICK, CLICK + 24], [1, 0], clamp),
          }} />
        )}
        <div style={{ position: "absolute", left: `calc(50% + ${mx}px)`, top: `calc(50% + ${my}px)`, opacity: manoVis,
          rotate: "-20deg" }}><Mano /></div>
      </div>
    </div>
  );
};
