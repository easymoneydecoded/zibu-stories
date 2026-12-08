import { Audio } from "@remotion/media";
import { loadFont } from "@remotion/google-fonts/Baloo2";
import {
  AbsoluteFill, CalculateMetadataFunction, Img, interpolate, Sequence, spring, staticFile, useCurrentFrame,
} from "remotion";
import { EpisodeProps } from "./Episode";
import { ALTO, BigText, charState, fondo, INVITADOS_V2, position, PropV2, Sprite } from "./EpisodeV2";
import { SubscribeButton } from "./Subscribe";
import { Line, Scene, Timeline } from "./types";

const { fontFamily } = loadFont("normal", { weights: ["800"], subsets: ["latin"] });
const clamp = { extrapolateLeft: "clamp", extrapolateRight: "clamp" } as const;

// ---------------------------------------------------------------------------------------------------------------
// Short gancho vertical (2026-12-08): avance de ~30-45 s del episodio (guion en story.short, scripts/make_short.py;
// timeline en public/ep/<id>/<lang>/short.json, build_episode.py --short). Termina con la pregunta del episodio y el
// boton de suscribirse.
// ---------------------------------------------------------------------------------------------------------------
const W = 1080, H = 1920;
// Zona segura de Shorts: abajo van el titulo y el canal (~20 %) y a la derecha los botones: los pies quedan por encima
const GROUND = 1600;
const BG_SCALE = H / 1080;                 // el fondo (1920x1080) cubre el alto: 3413 px de ancho
const BG_W = 1920 * BG_SCALE;
// Las x del guion (0.18-0.82) se juntan un poco y se corren a la izquierda: con el zoom no se salen del cuadro y a la
// derecha no quedan tapados por los botones de Me gusta / Comentar
const xv = (x: number) => 0.46 + (x - 0.5) * 0.86;

export const calculateShort: CalculateMetadataFunction<EpisodeProps> = async ({ props }) => {
  const res = await fetch(staticFile(`ep/${props.episode}/${props.lang}/short.json`));
  const timeline = (await res.json()) as Timeline;
  return { durationInFrames: timeline.durationInFrames, fps: timeline.fps, props: { ...props, timeline } };
};

// Subtitulo grande de la frase que suena: muchos padres ven el feed sin sonido
const Caption: React.FC<{ line: Line; f: number }> = ({ line, f }) => {
  const s = spring({ frame: f - line.start, fps: 30, config: { damping: 12, mass: 0.6 } });
  return (
    <div style={{ position: "absolute", top: 250, left: 70, right: 70, display: "flex", justifyContent: "center" }}>
      <div style={{
        fontFamily, fontWeight: 800, fontSize: 76, lineHeight: 1.12, textAlign: "center", color: "#3a2a7a",
        background: "rgba(255,255,255,0.92)", borderRadius: 44, padding: "22px 40px", scale: `${0.8 + 0.2 * s}`,
        boxShadow: "0 10px 0 rgba(0,0,0,0.12)",
      }}>{line.text}</div>
    </div>
  );
};

const ShortScene: React.FC<{ scene: Scene; tl: Timeline }> = ({ scene, tl }) => {
  const local = useCurrentFrame();
  const f = local + scene.start;
  const len = scene.end - scene.start;
  const fade = interpolate(local, [0, 6], [0, 1], clamp);
  // el fondo se desliza despacio (siempre se mueve algo) y la camara se acerca un poco a quien habla
  const pan = interpolate(local, [0, len], [-50, 50]);
  const idx = scene.lines.reduce((acc, l, i) => (l.start <= f ? i : acc), -1);
  const quien = idx >= 0 ? scene.cast.find((c) => c.who === scene.lines[idx].who) : undefined;
  const t = idx >= 0 ? spring({ frame: f - scene.lines[idx].start, fps: 30, config: { damping: 20, stiffness: 160 } }) : 0;
  const zoom = quien ? 1 + 0.07 * t : 1 + 0.03 * t;
  const ox = quien ? Math.min(0.7, Math.max(0.3, xv(quien.x))) * 100 : 50;
  const k = scene.cast.length >= 3 ? 0.86 : 1.1;  // con 3 personajes un poco mas pequenos para que quepan
  const linea = idx >= 0 && f <= scene.lines[idx].start + scene.lines[idx].dur + 12 ? scene.lines[idx] : undefined;
  const shownIdx = scene.lines.reduce((acc, l, i) => (l.show && f >= l.start ? i : acc), -1);
  const shown = shownIdx >= 0 && f < scene.lines[shownIdx].start + scene.lines[shownIdx].dur + 30 ? scene.lines[shownIdx] : undefined;
  const cta = scene.type === "subscribe" ? scene.lines[scene.lines.length - 1] : undefined;

  return (
    <AbsoluteFill style={{ opacity: fade }}>
      <AbsoluteFill style={{ scale: `${zoom}`, transformOrigin: `${ox}% 80%` }}>
        <Img src={staticFile(`v2/bg/${fondo(scene.bg, scene.time)}.png`)}
          style={{ position: "absolute", top: 0, left: (W - BG_W) / 2 + pan, width: BG_W, height: H }} />
        {(scene.props ?? []).map((p, i) => {
          const at = p.at ? scene.lines[p.at]?.start ?? scene.start : scene.start;
          if (f < at) return null;
          const appear = p.at ? spring({ frame: f - at, fps: 30, config: { damping: 9 } }) : 1;
          return <PropV2 key={i} p={{ ...p, x: xv(p.x) }} appear={appear} f={f} W={W} H={H} k={1.35} />;
        })}
        {scene.cast.map((c, i) => {
          const { x } = position(scene, c.who, f);
          const s = charState(scene, c.who, f);
          const isGuest = c.who === "guest" || c.who === "star";
          const folder = isGuest ? (INVITADOS_V2.includes(tl.guest) ? tl.guest : "piglet") : c.who;
          const who = isGuest ? "guest" : c.who;
          const h = (ALTO[who] ?? 400) * k;
          return (
            <div key={c.who} style={{ position: "absolute", left: xv(x) * W - h * 0.4, top: GROUND - h }}>
              <div style={{ scale: `${k}`, transformOrigin: "0 0" }}>
                <Sprite who={who} folder={folder} s={s} f={f} seed={i + 1} />
              </div>
            </div>
          );
        })}
      </AbsoluteFill>
      {shown?.show && <BigText text={shown.show.text} color={shown.show.color} since={f - shown.start} top={640} size={150} />}
      {linea && <Caption line={linea} f={f} />}
      {cta && f >= cta.start - 12 && (
        <div style={{ position: "absolute", top: 560, width: "100%" }}>
          <SubscribeButton lang={tl.lang} local={f - cta.start + 12} />
        </div>
      )}
    </AbsoluteFill>
  );
};

export const ShortV2: React.FC<EpisodeProps> = ({ timeline: tl }) => {
  if (!tl) return null;
  const lines: Line[] = tl.scenes.flatMap((s) => s.lines);
  return (
    <AbsoluteFill style={{ background: "#9fdcff", fontFamily }}>
      {tl.scenes.map((s) => (
        <Sequence key={s.id} from={s.start} durationInFrames={s.end - s.start} name={`Escena: ${s.id}`}>
          <ShortScene scene={s} tl={tl} />
        </Sequence>
      ))}
      <Audio src={staticFile(tl.music)} volume={0.35} />
      {lines.map((l) => (
        <Sequence key={l.src} from={l.start} name={`Voz: ${l.text}`}>
          <Audio src={staticFile(l.src)} />
        </Sequence>
      ))}
      {tl.sfx.map((s, i) => (
        <Sequence key={`sfx${i}`} from={s.at} durationInFrames={30} name={`Efecto: ${s.name}`}>
          <Audio src={staticFile(`sfx/${s.name}.wav`)} volume={0.45} />
        </Sequence>
      ))}
    </AbsoluteFill>
  );
};
