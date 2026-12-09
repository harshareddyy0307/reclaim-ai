import { useState } from "react";
import { Link } from "react-router-dom";
import {
  Fingerprint,
  Search,
  ScanLine,
  Network,
  ShieldCheck,
  PackageCheck,
  MapPin,
  Clock3,
  ScanEye,
  FlaskConical,
  FolderSearch,
  PackagePlus,
  LockKeyhole,
  ChevronDown,
  GitCompareArrows,
  FileText,
} from "lucide-react";
import PublicHeader from "../components/PublicHeader";
import { Brand } from "../components/ui";
import { agentNames } from "../api/models";
import { agentIcons, agentDescriptions } from "../components/agents";
const stages = [
  {
    name: "Report",
    desc: "Tell us what you lost or found. Add a photo and the details.",
    icon: FileText,
    tone: "violet",
  },
  {
    name: "Analyse",
    desc: "AI extracts visual clues and understands the item details.",
    icon: ScanLine,
    tone: "blue",
  },
  {
    name: "Match",
    desc: "Compare evidence across reports to find likely matches.",
    icon: Network,
    tone: "cyan",
  },
  {
    name: "Verify",
    desc: "Confirm ownership with private, item-specific questions.",
    icon: Fingerprint,
    tone: "amber",
  },
  {
    name: "Recover",
    desc: "Coordinate a secure handover and get your item back.",
    icon: PackageCheck,
    tone: "mint",
  },
];
const signals = [
  {
    name: "Visual",
    label: "Visual similarity",
    value: 96,
    desc: "Both photos show a dark leather bifold with edge stitching.",
    icon: ScanEye,
  },
  {
    name: "Location",
    label: "Location compatibility",
    value: 92,
    desc: "Both reports place the wallet at the campus library.",
    icon: MapPin,
  },
  {
    name: "Timeline",
    label: "Timeline compatibility",
    value: 94,
    desc: "The wallet was found 35 minutes after it was reported lost.",
    icon: Clock3,
  },
];
function EvidenceDemo() {
  const [selected, setSelected] = useState(0);
  const signal = signals[selected];
  return (
    <section className="evidence" aria-labelledby="demo-title">
      <div className="evidence-top">
        <span className="window-dots" aria-hidden="true">
          <i />
          <i />
          <i />
        </span>
        <span className="mono panel-caption" id="demo-title">
          Match intelligence
        </span>
        <span className="demo-tag">
          <FlaskConical size={12} /> Illustrative demo
        </span>
      </div>
      <div className="evidence-body">
        <div className="evidence-pair">
          {["lost", "found"].map((kind, i) => (
            <div className={"evidence-photo " + kind} key={kind}>
              <img
                src={"/media/wallet-" + kind + ".webp"}
                alt={
                  "Dark leather wallet in the illustrative " + kind + " report"
                }
              />
              <span className="photo-stamp">
                <i />
                {i ? "FOUND" : "LOST"}
              </span>
              <div className="photo-caption">
                <span>{i ? "Found report" : "Lost report"}</span>
                <small>{i ? "Library desk" : "Campus library"}</small>
              </div>
              {selected === 0 && (
                <div className="scan-overlay" key={selected}>
                  <i />
                  <i />
                  <i />
                  <i />
                  <b />
                </div>
              )}
            </div>
          ))}
          <span className="pair-connector" aria-hidden="true">
            <GitCompareArrows size={18} />
          </span>
        </div>
        <div className="signal-controls" aria-label="Explore matching signals">
          {signals.map((s, i) => (
            <button
              key={s.name}
              aria-pressed={selected === i}
              onClick={() => setSelected(i)}
            >
              <s.icon size={15} />
              {s.name}
            </button>
          ))}
        </div>
        <div className="signal-detail" aria-live="polite">
          <div>
            <span>{signal.label}</span>
            <strong>
              {signal.value}
              <small> / 100</small>
            </strong>
          </div>
          <div
            className="meter"
            role="meter"
            aria-label={signal.label}
            aria-valuenow={signal.value}
            aria-valuemin={0}
            aria-valuemax={100}
          >
            <i style={{ width: signal.value + "%" }} />
          </div>
          <p>{signal.desc}</p>
        </div>
        <div className="match-result">
          <span className="match-emblem">
            <Network size={19} />
          </span>
          <span>
            <b>Potential match detected</b>
            <small>Heuristic similarity score</small>
          </span>
          <strong>
            94<small>/100</small>
          </strong>
        </div>
      </div>
    </section>
  );
}
export default function Landing() {
  const [agent, setAgent] = useState(0);
  const Icon = agentIcons[agent];
  return (
    <>
      <PublicHeader />
      <main id="main-content" tabIndex={-1}>
        <section className="hero">
          <div className="wrap hero-grid">
            <div className="hero-copy min-w-0">
              <div className="product-label">
                <Fingerprint size={15} />
                The Lost &amp; Found Detective
              </div>
              <h1>
                Lost Something?
                <br />
                <span>Let AI Find It.</span>
              </h1>
              <p>
                Our intelligent detective agents connect lost belongings with
                found items using image intelligence, location analysis, smart
                matching and secure ownership verification.
              </p>
              <div className="cta-row">
                <Link to="/app/report/lost" className="btn primary">
                  <FolderSearch size={18} />
                  Report Lost Item
                </Link>
                <Link to="/app/report/found" className="btn secondary">
                  <PackagePlus size={18} />
                  Report Found Item
                </Link>
              </div>
              <div className="hero-foot">
                <ShieldCheck size={15} />
                Private by design
                <span />
                Verified handovers
              </div>
            </div>
            <EvidenceDemo />
          </div>
        </section>
        <section className="how section" id="how">
          <div className="wrap">
            <div className="section-label">
              <span />
              The workflow
            </div>
            <h2>
              How it works<span className="heading-dot">.</span>
            </h2>
            <p className="section-intro">
              Five steps from a missing belonging to a verified return.
            </p>
            <div className="stage-grid">
              {stages.map((s, i) => (
                <article className={"stage " + s.tone} key={s.name}>
                  <div className="stage-top">
                    <div className="tile-icon">
                      <s.icon size={22} />
                    </div>
                    <span className="step-number">0{i + 1}</span>
                  </div>
                  <h3>{s.name}</h3>
                  <p>{s.desc}</p>
                </article>
              ))}
            </div>
          </div>
        </section>
        <section className="section agents-section">
          <div className="wrap">
            <div className="section-label">
              <span />
              Agent intelligence
            </div>
            <h2>
              Meet the detectives<span className="heading-dot">.</span>
            </h2>
            <p className="section-intro">
              Seven specialized agents work together on each case.
            </p>
            <div className="agents-explorer">
              <div className="agent-choices">
                {agentNames.map((name, i) => {
                  const AgentIcon = agentIcons[i];
                  return (
                    <button
                      key={name}
                      aria-pressed={i === agent}
                      onClick={() => setAgent(i)}
                    >
                      <AgentIcon size={18} />
                      {name}
                      <ChevronDown size={14} />
                    </button>
                  );
                })}
              </div>
              <div className="agent-profile" aria-live="polite">
                <div className="orb">
                  <Icon size={40} />
                </div>
                <h3>{agentNames[agent]}</h3>
                <p>{agentDescriptions[agent]}</p>
              </div>
            </div>
          </div>
        </section>
        <section id="about" className="section about-section">
          <div className="wrap">
            <div className="section-label">
              <span />
              About ReclaimAI
            </div>
            <h2>
              Recovery built on trust<span className="heading-dot">.</span>
            </h2>
            <div className="trust-grid">
              {(
                [
                  [
                    LockKeyhole,
                    "Private evidence",
                    "Identifying marks and proof of ownership stay within the claim review process.",
                  ],
                  [
                    ShieldCheck,
                    "Verified ownership",
                    "Similarity highlights a lead. Private answers help reviewers make the ownership decision.",
                  ],
                  [
                    PackageCheck,
                    "Safe collection",
                    "Authorized participants receive the handover instructions and collection code.",
                  ],
                ] as const
              ).map(([I, title, desc]) => {
                const Tile = I;
                return (
                  <article key={String(title)}>
                    <Tile size={24} />
                    <h3>{String(title)}</h3>
                    <p>{String(desc)}</p>
                  </article>
                );
              })}
            </div>
          </div>
        </section>
      </main>
      <footer className="footer">
        <div className="wrap">
          <Brand />
          <span>The Lost &amp; Found Detective</span>
          <Link to="/browse">
            <Search size={15} />
            Browse items
          </Link>
        </div>
      </footer>
    </>
  );
}
