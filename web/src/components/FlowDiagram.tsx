// The agent graph (src/fairrent/agent/graph.py) drawn twice from one layout: left to right from two
// columns, top to bottom below. Only one shows. Code names appear on hover; a screen reader hears
// the steps as one description.
export type Node = readonly [name: string, label: string];

// an SVG radius cannot take the token by class in every browser: a test holds it to the card radius
const RADIUS = 14;
const LINE = "fill-none stroke-border-control";

type Box = { x: number; y: number; w: number; h: number };

function Words({ box, label }: { box: Box; label: string }) {
  const [first, ...rest] = label.split("|");
  const middle = box.x + box.w / 2;
  const top = box.y + box.h / 2 - (rest.length * 18) / 2 + 5;
  return (
    <g textAnchor="middle">
      {[first, ...rest].map((part, index) => (
        <text key={part} x={middle} y={top + index * 18} className="fill-ink text-label">
          {part}
        </text>
      ))}
    </g>
  );
}

function Frame({ box, marked, dashed }: { box: Box; marked?: boolean; dashed?: boolean }) {
  return (
    <rect
      x={box.x}
      y={box.y}
      width={box.w}
      height={box.h}
      rx={RADIUS}
      strokeWidth={marked ? 3 : 1.5}
      strokeDasharray={dashed ? "4 4" : undefined}
      className={`fill-canvas ${marked ? "stroke-primary" : "stroke-border-control"}`}
    />
  );
}

const Head = ({ x, y, turn }: { x: number; y: number; turn: number }) => (
  <path d="M-8 -5L0 0L-8 5" strokeWidth="1.5" transform={`translate(${x} ${y}) rotate(${turn})`} className={LINE} />
);

const Person = ({ x, y }: { x: number; y: number }) => (
  <g data-person transform={`translate(${x} ${y})`} strokeWidth="2" className="fill-none stroke-primary">
    <circle cx="12" cy="8" r="4" />
    <path d="M4 21c0-4.5 3.5-7 8-7s8 2.5 8 7" />
  </g>
);

const Note = ({ x, y, text, anchor = "middle" }: { x: number; y: number; text: string; anchor?: "middle" | "start" | "end" }) => (
  <text x={x} y={y} textAnchor={anchor} className="fill-ink-muted text-caption">
    {text}
  </text>
);

/** `changes`: whether a person can send the draft back (not on the public site). */
export function FlowDiagram({ nodes, changes }: { nodes: readonly Node[]; changes: boolean }) {
  const words =
    nodes.map(([, label]) => label.replace("|", " ")).join(", then ") +
    ". Too little data: search wider. Rents come from the data server." +
    (changes ? " A person can ask for changes to the draft." : "");
  // left to right: six nodes of 135 with gaps of 30
  const across = nodes.map((_, i) => ({ x: i * 165, y: 110, w: 135, h: 80 }));
  const down = nodes.map((_, i) => ({ x: 60, y: 8 + i * 112, w: 180, h: 80 }));
  const server = { x: 165, y: 250, w: 135, h: 56 };
  const serverDown = { x: 262, y: 120, w: 92, h: 80 };
  return (
    <>
      <svg data-flow role="img" aria-label={words} viewBox="-2 0 964 320" width="100%" className="hidden split:block">
        {across.slice(1).map((box) => (
          <g key={box.x}>
            <path d={`M${box.x - 30} 150H${box.x - 2}`} strokeWidth="1.5" className={LINE} />
            <Head x={box.x - 2} y={150} turn={0} />
          </g>
        ))}
        {/* too little data: check_results back to gather_data */}
        <path d="M397 110C397 50 232 50 232 108" strokeWidth="1.5" className={LINE} />
        <Head x={232} y={108} turn={90} />
        <Note x={315} y={50} text="too little data: search wider" />
        {changes && (
          <>
            {/* human_approval back to draft_report */}
            <path d="M727 110C727 50 562 50 562 108" strokeWidth="1.5" className={LINE} />
            <Head x={562} y={108} turn={90} />
            <Note x={645} y={50} text="changes asked for" />
          </>
        )}
        <Person x={715} y={196} />
        <path d="M232 190V248" strokeWidth="1.5" className={LINE} />
        <Head x={232} y={248} turn={90} />
        <Head x={232} y={192} turn={-90} />
        <Frame box={server} dashed />
        <Words box={server} label="MCP data server" />
        {nodes.map(([name, label], i) => (
          <g key={name}>
            <title>{name}</title>
            <Frame box={across[i]!} marked={name === "human_approval"} />
            <Words box={across[i]!} label={label} />
          </g>
        ))}
      </svg>
      <svg data-flow role="img" aria-label={words} viewBox="-52 0 412 656" width="100%" className="mx-auto max-w-sample split:hidden">
        {down.slice(1).map((box) => (
          <g key={box.y}>
            <path d={`M150 ${box.y - 32}V${box.y - 2}`} strokeWidth="1.5" className={LINE} />
            <Head x={150} y={box.y - 2} turn={90} />
          </g>
        ))}
        <path d="M60 272C18 272 18 160 58 160" strokeWidth="1.5" className={LINE} />
        <Head x={58} y={160} turn={0} />
        <Note x={20} y={216} text="search" anchor="end" />
        <Note x={20} y={232} text="wider" anchor="end" />
        {changes && (
          <>
            <path d="M60 496C18 496 18 384 58 384" strokeWidth="1.5" className={LINE} />
            <Head x={58} y={384} turn={0} />
            <Note x={20} y={432} text="changes" anchor="end" />
            <Note x={20} y={448} text="asked" anchor="end" />
          </>
        )}
        <Person x={250} y={476} />
        <path d="M242 160H260" strokeWidth="1.5" className={LINE} />
        <Head x={260} y={160} turn={0} />
        <Head x={242} y={160} turn={180} />
        <Frame box={serverDown} dashed />
        <Words box={serverDown} label="MCP data|server" />
        {nodes.map(([name, label], i) => (
          <g key={name}>
            <title>{name}</title>
            <Frame box={down[i]!} marked={name === "human_approval"} />
            <Words box={down[i]!} label={label} />
          </g>
        ))}
      </svg>
    </>
  );
}
