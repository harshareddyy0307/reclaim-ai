/**
 * Zero-dependency ISO/IEC 18004 Byte-mode QR Code SVG renderer (Versions 1..5, ECC Level L).
 * Renders crisp high-contrast SVG modules for scannable authorized handover tokens.
 */

const GF_EXP = new Uint8Array(512);
const GF_LOG = new Uint8Array(256);
(() => {
  let x = 1;
  for (let i = 0; i < 255; i++) {
    GF_EXP[i] = x;
    GF_LOG[x] = i;
    x <<= 1;
    if (x & 0x100) x ^= 0x11d;
  }
  for (let i = 255; i < 512; i++) GF_EXP[i] = GF_EXP[i - 255];
})();

function gfMul(a: number, b: number): number {
  return a === 0 || b === 0 ? 0 : GF_EXP[GF_LOG[a] + GF_LOG[b]];
}

function rsGenerator(degree: number): number[] {
  let poly = [1];
  for (let i = 0; i < degree; i++) {
    const next = new Array<number>(poly.length + 1).fill(0);
    for (let j = 0; j < poly.length; j++) {
      next[j] ^= poly[j];
      next[j + 1] ^= gfMul(poly[j], GF_EXP[i]);
    }
    poly = next;
  }
  return poly;
}

function rsEncode(data: number[], ecLen: number): number[] {
  const gen = rsGenerator(ecLen);
  const res = new Array<number>(data.length + ecLen).fill(0);
  for (let i = 0; i < data.length; i++) res[i] = data[i];
  for (let i = 0; i < data.length; i++) {
    const factor = res[i];
    if (factor !== 0) {
      for (let j = 0; j < gen.length; j++) {
        res[i + j] ^= gfMul(gen[j], factor);
      }
    }
  }
  return res.slice(data.length);
}

// Single-block Version 1-5 ECC-L specifications
const SPECS = [
  { ver: 1, size: 21, dataBytes: 19, ecBytes: 7, align: [] as number[] },
  { ver: 2, size: 25, dataBytes: 34, ecBytes: 10, align: [6, 18] },
  { ver: 3, size: 29, dataBytes: 55, ecBytes: 15, align: [6, 22] },
  { ver: 4, size: 33, dataBytes: 80, ecBytes: 20, align: [6, 26] },
  { ver: 5, size: 37, dataBytes: 108, ecBytes: 26, align: [6, 30] },
];

function formatBits(mask: number): number {
  const data = (1 << 3) | mask; // ECC Level L = 01
  let rem = data << 10;
  for (let i = 14; i >= 10; i--) {
    if ((rem >> i) & 1) rem ^= 0x537 << (i - 10);
  }
  return ((data << 10) | rem) ^ 0x5412;
}

export function encodeQrMatrix(text: string): boolean[][] {
  const bytes = new TextEncoder().encode(text);
  const spec =
    SPECS.find((s) => bytes.length + 2 <= s.dataBytes) ||
    SPECS[SPECS.length - 1];
  const payload = bytes.slice(0, spec.dataBytes - 2);
  const n = spec.size;

  // Build bitstream: mode (0100 = Byte, 4 bits) + len (8 bits) + payload + terminator + pad
  const bits: number[] = [];
  const pushBits = (val: number, count: number) => {
    for (let i = count - 1; i >= 0; i--) bits.push((val >> i) & 1);
  };
  pushBits(0b0100, 4);
  pushBits(payload.length, 8);
  for (const b of payload) pushBits(b, 8);
  const maxBits = spec.dataBytes * 8;
  pushBits(0, Math.min(4, maxBits - bits.length));
  while (bits.length % 8 !== 0) bits.push(0);
  const padBytes = [0xec, 0x11];
  let pi = 0;
  while (bits.length < maxBits) {
    pushBits(padBytes[pi % 2], 8);
    pi++;
  }

  const dataCw: number[] = [];
  for (let i = 0; i < bits.length; i += 8) {
    let v = 0;
    for (let j = 0; j < 8; j++) v = (v << 1) | bits[i + j];
    dataCw.push(v);
  }
  const ecCw = rsEncode(dataCw, spec.ecBytes);
  const fullCw = [...dataCw, ...ecCw];
  const fullBits: number[] = [];
  for (const cw of fullCw) {
    for (let i = 7; i >= 0; i--) fullBits.push((cw >> i) & 1);
  }

  const grid: number[][] = Array.from({ length: n }, () =>
    new Array(n).fill(-1),
  );
  const reserved: boolean[][] = Array.from({ length: n }, () =>
    new Array(n).fill(false),
  );

  const placeFinder = (r0: number, c0: number) => {
    for (let dr = -1; dr <= 7; dr++) {
      for (let dc = -1; dc <= 7; dc++) {
        const r = r0 + dr;
        const c = c0 + dc;
        if (r < 0 || r >= n || c < 0 || c >= n) continue;
        const dark =
          dr >= 0 &&
          dr <= 6 &&
          dc >= 0 &&
          dc <= 6 &&
          (dr === 0 ||
            dr === 6 ||
            dc === 0 ||
            dc === 6 ||
            (dr >= 2 && dr <= 4 && dc >= 2 && dc <= 4));
        grid[r][c] = dark ? 1 : 0;
        reserved[r][c] = true;
      }
    }
  };

  placeFinder(0, 0);
  placeFinder(0, n - 7);
  placeFinder(n - 7, 0);

  if (spec.align.length === 2) {
    const ar = spec.align[1];
    const ac = spec.align[1];
    for (let dr = -2; dr <= 2; dr++) {
      for (let dc = -2; dc <= 2; dc++) {
        const r = ar + dr;
        const c = ac + dc;
        grid[r][c] =
          Math.abs(dr) === 2 || Math.abs(dc) === 2 || (dr === 0 && dc === 0)
            ? 1
            : 0;
        reserved[r][c] = true;
      }
    }
  }

  for (let i = 8; i < n - 8; i++) {
    if (!reserved[6][i]) {
      grid[6][i] = i % 2 === 0 ? 1 : 0;
      reserved[6][i] = true;
    }
    if (!reserved[i][6]) {
      grid[i][6] = i % 2 === 0 ? 1 : 0;
      reserved[i][6] = true;
    }
  }
  grid[n - 8][8] = 1;
  reserved[n - 8][8] = true;

  for (let i = 0; i < 9; i++) {
    if (i !== 6) {
      reserved[8][i] = true;
      reserved[i][8] = true;
    }
  }
  for (let i = n - 8; i < n; i++) reserved[8][i] = true;
  for (let i = n - 7; i < n; i++) reserved[i][8] = true;

  // Zigzag module fill
  let bitIdx = 0;
  let up = true;
  for (let col = n - 1; col > 0; col -= 2) {
    if (col === 6) col--;
    for (let step = 0; step < n; step++) {
      const r = up ? n - 1 - step : step;
      for (let dc = 0; dc < 2; dc++) {
        const c = col - dc;
        if (!reserved[r][c]) {
          grid[r][c] = bitIdx < fullBits.length ? fullBits[bitIdx] : 0;
          bitIdx++;
        }
      }
    }
    up = !up;
  }

  // Evaluate mask 0..7 and select lowest penalty
  let bestMask = 0;
  let bestScore = Infinity;
  const applyMask = (mask: number) => {
    const out = grid.map((row, r) =>
      row.map((val, c) => {
        if (reserved[r][c]) return val === 1;
        const flip =
          mask === 0
            ? (r + c) % 2 === 0
            : mask === 1
              ? r % 2 === 0
              : mask === 2
                ? c % 3 === 0
                : mask === 3
                  ? (r + c) % 3 === 0
                  : mask === 4
                    ? (Math.floor(r / 2) + Math.floor(c / 3)) % 2 === 0
                    : mask === 5
                      ? ((r * c) % 2) + ((r * c) % 3) === 0
                      : mask === 6
                        ? (((r * c) % 2) + ((r * c) % 3)) % 2 === 0
                        : (((r + c) % 2) + ((r * c) % 3)) % 2 === 0;
        return flip ? val !== 1 : val === 1;
      }),
    );
    const fmt = formatBits(mask);
    for (let i = 0; i <= 5; i++) {
      const b = !!((fmt >> (14 - i)) & 1);
      out[8][i] = b;
      out[n - 1 - i][8] = b;
    }
    out[8][7] = !!((fmt >> 8) & 1);
    out[n - 7][8] = !!((fmt >> 8) & 1);
    out[8][8] = !!((fmt >> 7) & 1);
    out[7][8] = !!((fmt >> 6) & 1);
    for (let i = 0; i <= 5; i++) {
      const b = !!((fmt >> i) & 1);
      out[i][8] = b;
      out[8][n - 1 - i] = b;
    }
    out[8][n - 7] = !!((fmt >> 6) & 1);
    out[8][n - 8] = !!((fmt >> 7) & 1);
    return out;
  };

  for (let m = 0; m < 8; m++) {
    const mat = applyMask(m);
    let score = 0;
    for (let r = 0; r < n; r++) {
      let run = 1;
      for (let c = 1; c < n; c++) {
        if (mat[r][c] === mat[r][c - 1]) run++;
        else {
          if (run >= 5) score += 3 + (run - 5);
          run = 1;
        }
      }
      if (run >= 5) score += 3 + (run - 5);
    }
    for (let c = 0; c < n; c++) {
      let run = 1;
      for (let r = 1; r < n; r++) {
        if (mat[r][c] === mat[r - 1][c]) run++;
        else {
          if (run >= 5) score += 3 + (run - 5);
          run = 1;
        }
      }
      if (run >= 5) score += 3 + (run - 5);
    }
    if (score < bestScore) {
      bestScore = score;
      bestMask = m;
    }
  }

  return applyMask(bestMask);
}

export function QrCode({
  value,
  label = "Single-use recovery handover QR code",
  size = 152,
}: {
  value: string;
  label?: string;
  size?: number;
}) {
  const matrix = encodeQrMatrix(value);
  const n = matrix.length;
  const quiet = 2;
  const view = n + quiet * 2;
  return (
    <svg
      role="img"
      aria-label={label}
      width={size}
      height={size}
      viewBox={`0 0 ${view} ${view}`}
      style={{
        background: "#ffffff",
        borderRadius: "8px",
        padding: "6px",
        display: "block",
      }}
    >
      <rect width={view} height={view} fill="#ffffff" />
      {matrix.map((row, r) =>
        row.map((dark, c) =>
          dark ? (
            <rect
              key={`${r}-${c}`}
              x={c + quiet}
              y={r + quiet}
              width={1}
              height={1}
              fill="#0b0f17"
            />
          ) : null,
        ),
      )}
    </svg>
  );
}
