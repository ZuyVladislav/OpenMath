import React, { useEffect, useMemo, useRef, useState } from "react";
import { useI18n } from "../i18n";

export interface StlTriangle {
  v0: [number, number, number];
  v1: [number, number, number];
  v2: [number, number, number];
  n: [number, number, number];
}

export interface ParsedStlMesh {
  triangles: StlTriangle[];
  center: [number, number, number];
  radius: number;
  bbox: [number, number, number];
  volumeMm3: number;
}

function base64ToUint8Array(b64: string): Uint8Array {
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) {
    out[i] = bin.charCodeAt(i);
  }
  return out;
}

function computeNormal(
  v0: [number, number, number],
  v1: [number, number, number],
  v2: [number, number, number]
): [number, number, number] {
  const ux = v1[0] - v0[0];
  const uy = v1[1] - v0[1];
  const uz = v1[2] - v0[2];
  const vx = v2[0] - v0[0];
  const vy = v2[1] - v0[1];
  const vz = v2[2] - v0[2];
  const nx = uy * vz - uz * vy;
  const ny = uz * vx - ux * vz;
  const nz = ux * vy - uy * vx;
  const len = Math.hypot(nx, ny, nz) || 1;
  return [nx / len, ny / len, nz / len];
}

export function parseStlBytes(bytes: Uint8Array): ParsedStlMesh {
  const triangles: StlTriangle[] = [];
  let isBinary = false;
  if (bytes.length >= 84) {
    const dv = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    const triCount = dv.getUint32(80, true);
    if (84 + triCount * 50 === bytes.length) {
      isBinary = true;
      let off = 84;
      for (let i = 0; i < triCount; i++) {
        const nx = dv.getFloat32(off, true);
        const ny = dv.getFloat32(off + 4, true);
        const nz = dv.getFloat32(off + 8, true);
        const v0: [number, number, number] = [
          dv.getFloat32(off + 12, true),
          dv.getFloat32(off + 16, true),
          dv.getFloat32(off + 20, true),
        ];
        const v1: [number, number, number] = [
          dv.getFloat32(off + 24, true),
          dv.getFloat32(off + 28, true),
          dv.getFloat32(off + 32, true),
        ];
        const v2: [number, number, number] = [
          dv.getFloat32(off + 36, true),
          dv.getFloat32(off + 40, true),
          dv.getFloat32(off + 44, true),
        ];
        const nLen = Math.hypot(nx, ny, nz);
        const n: [number, number, number] =
          nLen > 1e-6 ? [nx / nLen, ny / nLen, nz / nLen] : computeNormal(v0, v1, v2);
        triangles.push({ v0, v1, v2, n });
        off += 50;
      }
    }
  }

  if (!isBinary) {
    const text = new TextDecoder("utf-8").decode(bytes);
    const vertRe = /vertex\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)/g;
    const verts: Array<[number, number, number]> = [];
    let m: RegExpExecArray | null;
    while ((m = vertRe.exec(text)) !== null) {
      verts.push([Number(m[1]), Number(m[2]), Number(m[3])]);
    }
    for (let i = 0; i + 2 < verts.length; i += 3) {
      const v0 = verts[i];
      const v1 = verts[i + 1];
      const v2 = verts[i + 2];
      triangles.push({ v0, v1, v2, n: computeNormal(v0, v1, v2) });
    }
  }

  let minX = Infinity;
  let minY = Infinity;
  let minZ = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  let maxZ = -Infinity;
  let signedVol6 = 0;

  for (const tri of triangles) {
    const pts = [tri.v0, tri.v1, tri.v2];
    for (const [x, y, z] of pts) {
      if (x < minX) minX = x;
      if (y < minY) minY = y;
      if (z < minZ) minZ = z;
      if (x > maxX) maxX = x;
      if (y > maxY) maxY = y;
      if (z > maxZ) maxZ = z;
    }
    const [ax, ay, az] = tri.v0;
    const [bx, by, bz] = tri.v1;
    const [cx, cy, cz] = tri.v2;
    signedVol6 +=
      ax * (by * cz - bz * cy) +
      ay * (bz * cx - bx * cz) +
      az * (bx * cy - by * cx);
  }

  if (!Number.isFinite(minX)) {
    return { triangles: [], center: [0, 0, 0], radius: 1, bbox: [0, 0, 0], volumeMm3: 0 };
  }

  const center: [number, number, number] = [
    (minX + maxX) / 2,
    (minY + maxY) / 2,
    (minZ + maxZ) / 2,
  ];
  const dx = maxX - minX;
  const dy = maxY - minY;
  const dz = maxZ - minZ;
  const radius = Math.max(1e-3, Math.hypot(dx, dy, dz) / 2);

  return {
    triangles,
    center,
    radius,
    bbox: [dx, dy, dz],
    volumeMm3: Math.abs(signedVol6) / 6,
  };
}

interface StlPreview3DProps {
  stlBase64: string | null;
  partLabel: string;
  loading?: boolean;
  watertight?: boolean;
  serverVolumeCm3?: number;
  onDownloadStl: () => void;
}

export const StlPreview3D: React.FC<StlPreview3DProps> = ({
  stlBase64,
  partLabel,
  loading = false,
  watertight,
  serverVolumeCm3,
  onDownloadStl,
}) => {
  const { t } = useI18n();
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [yaw, setYaw] = useState<number>(0.68);
  const [pitch, setPitch] = useState<number>(0.52);
  const [zoom, setZoom] = useState<number>(1.32);
  const [wireframe, setWireframe] = useState<boolean>(false);
  const dragRef = useRef<{ x: number; y: number; yaw: number; pitch: number } | null>(null);

  const mesh = useMemo<ParsedStlMesh | null>(() => {
    if (!stlBase64) return null;
    try {
      return parseStlBytes(base64ToUint8Array(stlBase64));
    } catch {
      return null;
    }
  }, [stlBase64]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const w = canvas.width;
    const h = canvas.height;
    ctx.clearRect(0, 0, w, h);

    // Subtle CAD studio background gradient
    const bg = ctx.createLinearGradient(0, 0, 0, h);
    bg.addColorStop(0, "#f8fafc");
    bg.addColorStop(1, "#e2e8f0");
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, w, h);

    if (!mesh || mesh.triangles.length === 0) {
      ctx.fillStyle = "#475569";
      ctx.font = "13px Arial, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText(loading ? t("stl.loading") : t("stl.empty"), w / 2, h / 2);
      return;
    }

    const cy = Math.cos(yaw);
    const sy = Math.sin(yaw);
    const cp = Math.cos(pitch);
    const sp = Math.sin(pitch);

    const scale = (Math.min(w, h) * 0.42 * zoom) / mesh.radius;
    const ox = w / 2;
    const oy = h / 2 + 4;
    const [cx0, cy0, cz0] = mesh.center;

    const rotPt = (p: [number, number, number]): [number, number, number] => {
      const x = p[0] - cx0;
      const y = p[1] - cy0;
      const z = p[2] - cz0;
      // Rotate around Z (yaw), then tilt around X (pitch)
      const x1 = x * cy - y * sy;
      const y1 = x * sy + y * cy;
      const z1 = z;
      const y2 = y1 * cp - z1 * sp;
      const z2 = y1 * sp + z1 * cp;
      return [x1, z2, y2];
    };

    const rotVec = (v: [number, number, number]): [number, number, number] => {
      const x1 = v[0] * cy - v[1] * sy;
      const y1 = v[0] * sy + v[1] * cy;
      const z1 = v[2];
      const y2 = y1 * cp - z1 * sp;
      const z2 = y1 * sp + z1 * cp;
      return [x1, z2, y2];
    };

    // Two directional lights (key + cool rim) in view space
    const l1: [number, number, number] = [0.46, 0.72, 0.52];
    const l2: [number, number, number] = [-0.55, -0.35, 0.75];

    const projected: Array<{
      depth: number;
      p0: [number, number];
      p1: [number, number];
      p2: [number, number];
      shade: number;
    }> = [];

    for (const tri of mesh.triangles) {
      const r0 = rotPt(tri.v0);
      const r1 = rotPt(tri.v1);
      const r2 = rotPt(tri.v2);
      const rn = rotVec(tri.n);
      // Back-face culling for clean watertight solids unless wireframe is enabled
      if (!wireframe && rn[2] < -0.15) continue;

      const d1 = Math.max(0, rn[0] * l1[0] + rn[1] * l1[1] + rn[2] * l1[2]);
      const d2 = Math.max(0, rn[0] * l2[0] + rn[1] * l2[1] + rn[2] * l2[2]);
      const shade = Math.min(1, 0.24 + 0.62 * d1 + 0.18 * d2);

      projected.push({
        depth: (r0[2] + r1[2] + r2[2]) / 3,
        p0: [ox + r0[0] * scale, oy - r0[1] * scale],
        p1: [ox + r1[0] * scale, oy - r1[1] * scale],
        p2: [ox + r2[0] * scale, oy - r2[1] * scale],
        shade,
      });
    }

    projected.sort((a, b) => a.depth - b.depth);

    ctx.lineJoin = "round";
    for (const f of projected) {
      ctx.beginPath();
      ctx.moveTo(f.p0[0], f.p0[1]);
      ctx.lineTo(f.p1[0], f.p1[1]);
      ctx.lineTo(f.p2[0], f.p2[1]);
      ctx.closePath();

      if (!wireframe) {
        // Steel-blue CAD shading
        const r = Math.round(72 + f.shade * 124);
        const g = Math.round(104 + f.shade * 116);
        const b = Math.round(138 + f.shade * 102);
        ctx.fillStyle = `rgb(${r},${g},${b})`;
        ctx.fill();
        ctx.strokeStyle = "rgba(15, 23, 42, 0.16)";
        ctx.lineWidth = 0.55;
        ctx.stroke();
      } else {
        ctx.strokeStyle = "#1e3a8a";
        ctx.lineWidth = 0.7;
        ctx.stroke();
      }
    }

    // Draw miniature XYZ orientation triad in bottom-left corner
    const tx = 36;
    const ty = h - 32;
    const axLen = 22;
    const axes: Array<{ vec: [number, number, number]; col: string; lbl: string }> = [
      { vec: [1, 0, 0], col: "#dc2626", lbl: "X" },
      { vec: [0, 1, 0], col: "#16a34a", lbl: "Y" },
      { vec: [0, 0, 1], col: "#2563eb", lbl: "Z" },
    ];
    ctx.font = "bold 10px Consolas, monospace";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    for (const ax of axes) {
      const rv = rotVec(ax.vec);
      const ex = tx + rv[0] * axLen;
      const ey = ty - rv[1] * axLen;
      ctx.strokeStyle = ax.col;
      ctx.lineWidth = 1.6;
      ctx.beginPath();
      ctx.moveTo(tx, ty);
      ctx.lineTo(ex, ey);
      ctx.stroke();
      ctx.fillStyle = ax.col;
      ctx.fillText(ax.lbl, tx + rv[0] * (axLen + 9), ty - rv[1] * (axLen + 9));
    }
  }, [mesh, yaw, pitch, zoom, wireframe, loading, t]);

  const handleMouseDown = (e: React.MouseEvent<HTMLCanvasElement>) => {
    dragRef.current = { x: e.clientX, y: e.clientY, yaw, pitch };
    const onMove = (ev: MouseEvent) => {
      const d = dragRef.current;
      if (!d) return;
      setYaw(d.yaw + (ev.clientX - d.x) * 0.012);
      setPitch(Math.max(-1.45, Math.min(1.45, d.pitch + (ev.clientY - d.y) * 0.012)));
    };
    const onUp = () => {
      dragRef.current = null;
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
  };

  const volCm3 = serverVolumeCm3 ?? (mesh ? mesh.volumeMm3 / 1000 : 0);

  return (
    <div className="om-stl-viewer" aria-label="Интерактивный 3D STL вьювер">
      <div className="om-stl-head">
        <div className="om-stl-meta">
          <strong>3D STL: {partLabel}</strong>
          {mesh && (
            <>
              <span className="om-stl-pill">
                {t("stl.triangles")}: {mesh.triangles.length}
              </span>
              <span className="om-stl-pill">
                V = {volCm3.toFixed(1)} cm³
              </span>
              <span className="om-stl-pill">
                {mesh.bbox.map((b) => Math.round(b)).join("×")} mm
              </span>
              {watertight && <span className="om-stl-pill om-stl-ok">Watertight ✓</span>}
            </>
          )}
        </div>
        <div className="om-stl-controls">
          <button
            type="button"
            className="om-mini-btn"
            onClick={() => setZoom((z) => Math.min(2.4, Number((z + 0.15).toFixed(2))))}
            title="Приблизить"
          >
            +
          </button>
          <button
            type="button"
            className="om-mini-btn"
            onClick={() => setZoom((z) => Math.max(0.45, Number((z - 0.15).toFixed(2))))}
            title="Отдалить"
          >
            −
          </button>
          <button
            type="button"
            className={`om-mini-btn ${wireframe ? "om-mini-btn-active" : ""}`}
            onClick={() => setWireframe((v) => !v)}
          >
            {t("stl.wireframe")}
          </button>
          <button
            type="button"
            className="om-mini-btn"
            onClick={() => {
              setYaw(0.68);
              setPitch(0.52);
              setZoom(1.32);
            }}
          >
            {t("stl.reset")}
          </button>
          <button
            type="button"
            className="om-btn om-btn-primary"
            style={{ padding: "3px 8px", fontSize: "11.5px" }}
            disabled={!stlBase64}
            onClick={onDownloadStl}
          >
            {t("stl.download")}
          </button>
        </div>
      </div>
      <canvas
        ref={canvasRef}
        className="om-stl-canvas"
        width={620}
        height={290}
        onMouseDown={handleMouseDown}
        onWheel={(e) => {
          e.preventDefault();
          const d = e.deltaY < 0 ? 0.1 : -0.1;
          setZoom((z) => Math.max(0.45, Math.min(2.4, Number((z + d).toFixed(2)))));
        }}
      />
      <div className="om-stl-footer">
        <div className="om-stl-hint">{t("stl.dragHint")}</div>
        {mesh && (
          <div className="om-stl-dims-badge" data-testid="stl-dims-badge">
            {Math.round(mesh.bbox[0])} × {Math.round(mesh.bbox[1])} × {Math.round(mesh.bbox[2])}{" "}
            {t("stl.dimsMm")} · {mesh.triangles.length} {t("stl.dimsTriangles")}
          </div>
        )}
      </div>
    </div>
  );
};
