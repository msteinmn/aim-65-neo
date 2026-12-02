import base64
from io import BytesIO
from PIL import Image

def to_data_uri(path, max_w, quality=72):
    im = Image.open(path).convert("RGB")
    if im.width > max_w:
        h = int(im.height * (max_w / im.width))
        im = im.resize((max_w, h), Image.LANCZOS)
    buf = BytesIO()
    im.save(buf, format="JPEG", quality=quality, optimize=True)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{b64}"

hero_uri = to_data_uri("input_file_7.png", 960, 72)
pcb_3d_uri = to_data_uri("input_file_1.png", 640, 70)
pcb_traces_uri = to_data_uri("input_file_0.png", 640, 70)

html_template = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>AIM-65 NEO — Silicon. Understood.</title>
<style>
  :root {{
    --bg: #000000;
    --surface: #0b0c10;
    --surface-2: #11131a;
    --border: rgba(255, 255, 255, 0.11);
    --text: #f5f5f7;
    --muted: #9a9da6;
    --cyan: #5ce1e6;
    --blue: #3b82f6;
    --green: #34d399;
  }}

  * {{
    box-sizing: border-box;
    margin: 0;
    padding: 0;
  }}

  html {{
    background: var(--bg);
    color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "SF Pro Display", "SF Pro Text", "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
    -webkit-font-smoothing: antialiased;
    scroll-behavior: smooth;
  }}

  body {{
    background: var(--bg);
    overflow-x: hidden;
    line-height: 1.55;
  }}

  /* HERO */
  .hero {{
    position: relative;
    min-height: 92vh;
    display: flex;
    align-items: center;
    background: #000;
    overflow: hidden;
    border-bottom: 1px solid var(--border);
  }}

  .hero-stage {{
    position: absolute;
    inset: 0;
    display: flex;
    justify-content: flex-end;
    align-items: center;
    perspective: 1400px;
    pointer-events: none;
  }}

  .hero-media-wrap {{
    position: relative;
    width: 100%;
    height: 100%;
    transform-style: preserve-3d;
    transition: transform 0.25s ease-out;
  }}

  .hero-img {{
    width: 100%;
    height: 100%;
    object-fit: cover;
    object-position: 68% center;
    display: block;
    filter: contrast(1.04) saturate(1.06);
  }}

  .hero-scrim {{
    position: absolute;
    inset: 0;
    background:
      linear-gradient(90deg, #000000 0%, rgba(0,0,0,0.94) 28%, rgba(0,0,0,0.58) 50%, rgba(0,0,0,0.08) 74%, rgba(0,0,0,0.25) 100%),
      linear-gradient(180deg, rgba(0,0,0,0.55) 0%, transparent 18%, transparent 82%, #000000 100%);
    pointer-events: none;
  }}

  #lightning-canvas {{
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    mix-blend-mode: screen;
    pointer-events: none;
  }}

  .hero-content {{
    position: relative;
    z-index: 3;
    max-width: 1200px;
    width: 100%;
    margin: 0 auto;
    padding: 5rem 2rem;
  }}

  .hero-copy {{
    max-width: 540px;
  }}

  .eyebrow {{
    display: inline-flex;
    align-items: center;
    gap: 0.5rem;
    font-size: 0.78rem;
    font-weight: 600;
    letter-spacing: 0.16em;
    text-transform: uppercase;
    color: var(--cyan);
    margin-bottom: 1.1rem;
  }}

  .eyebrow-dot {{
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background: var(--cyan);
    box-shadow: 0 0 12px var(--cyan);
  }}

  h1 {{
    font-size: clamp(3rem, 6.2vw, 5.2rem);
    font-weight: 700;
    letter-spacing: -0.035em;
    line-height: 1.02;
    margin-bottom: 0.9rem;
    background: linear-gradient(180deg, #ffffff 0%, #b8bec9 100%);
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
  }}

  .hero-sub {{
    font-size: clamp(1.25rem, 2.2vw, 1.65rem);
    font-weight: 500;
    letter-spacing: -0.015em;
    color: #e4e7ec;
    margin-bottom: 1.25rem;
  }}

  .hero-lead {{
    font-size: 1.05rem;
    color: var(--muted);
    margin-bottom: 2rem;
    max-width: 48ch;
  }}

  .hero-pills {{
    display: flex;
    flex-wrap: wrap;
    gap: 0.65rem;
  }}

  .pill {{
    padding: 0.45rem 0.9rem;
    border-radius: 999px;
    font-size: 0.82rem;
    font-weight: 500;
    color: #e5e7eb;
    background: rgba(255, 255, 255, 0.06);
    border: 1px solid rgba(255, 255, 255, 0.14);
    backdrop-filter: blur(10px);
  }}

  /* SECTIONS */
  .container {{
    max-width: 1160px;
    margin: 0 auto;
    padding: 6rem 2rem;
  }}

  .section-divider {{
    border: 0;
    height: 1px;
    background: linear-gradient(90deg, transparent, rgba(255,255,255,0.12), transparent);
  }}

  .section-kicker {{
    font-size: 0.78rem;
    font-weight: 600;
    letter-spacing: 0.16em;
    text-transform: uppercase;
    color: var(--cyan);
    margin-bottom: 0.65rem;
  }}

  h2 {{
    font-size: clamp(2rem, 3.8vw, 3.1rem);
    font-weight: 700;
    letter-spacing: -0.03em;
    line-height: 1.1;
    margin-bottom: 1rem;
  }}

  .section-intro {{
    font-size: 1.12rem;
    color: var(--muted);
    max-width: 64ch;
    margin-bottom: 3rem;
  }}

  /* PHILOSOPHY 3-COL */
  .grid-3 {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
    gap: 1.5rem;
  }}

  .card {{
    position: relative;
    background: radial-gradient(600px circle at var(--mx, 50%) var(--my, 0%), rgba(92, 225, 230, 0.11), transparent 45%), var(--surface);
    border: 1px solid var(--border);
    border-radius: 22px;
    padding: 2rem;
    transition: transform 0.25s ease, border-color 0.25s ease;
  }}

  .card:hover {{
    transform: translateY(-3px);
    border-color: rgba(92, 225, 230, 0.35);
  }}

  .card h3 {{
    font-size: 1.25rem;
    font-weight: 600;
    letter-spacing: -0.015em;
    margin-bottom: 0.65rem;
    color: #fff;
  }}

  .card p {{
    color: var(--muted);
    font-size: 0.97rem;
  }}

  /* INTERACTIVE BOARD INSPECTOR */
  .inspector-wrap {{
    margin-bottom: 3rem;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 26px;
    padding: 1.5rem;
    box-shadow: 0 30px 80px rgba(0, 0, 0, 0.75);
  }}

  .inspector-header {{
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: center;
    gap: 1rem;
    margin-bottom: 1rem;
    padding: 0 0.4rem;
  }}

  .inspector-title {{
    font-size: 0.95rem;
    font-weight: 600;
    color: #e5e7eb;
  }}

  .inspector-hint {{
    font-size: 0.82rem;
    color: var(--cyan);
  }}

  .compare-box {{
    position: relative;
    width: 100%;
    aspect-ratio: 1024 / 887;
    max-height: 680px;
    border-radius: 18px;
    overflow: hidden;
    user-select: none;
    touch-action: pan-y;
    background: #050608;
    cursor: ew-resize;
  }}

  .compare-box img {{
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    object-fit: contain;
    display: block;
    pointer-events: none;
  }}

  .compare-overlay {{
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    clip-path: inset(0 50% 0 0);
  }}

  .compare-divider {{
    position: absolute;
    top: 0;
    bottom: 0;
    left: 50%;
    width: 2px;
    background: var(--cyan);
    box-shadow: 0 0 18px var(--cyan);
    pointer-events: none;
    transform: translateX(-50%);
  }}

  .compare-handle {{
    position: absolute;
    top: 50%;
    left: 50%;
    transform: translate(-50%, -50%);
    width: 44px;
    height: 44px;
    border-radius: 50%;
    background: rgba(8, 12, 18, 0.9);
    border: 2px solid var(--cyan);
    color: var(--cyan);
    display: flex;
    align-items: center;
    justify-content: center;
    font-weight: 700;
    font-size: 0.85rem;
    box-shadow: 0 0 24px rgba(92, 225, 230, 0.55);
  }}

  .compare-badge {{
    position: absolute;
    bottom: 14px;
    padding: 0.35rem 0.75rem;
    border-radius: 999px;
    font-size: 0.75rem;
    font-weight: 600;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    background: rgba(0, 0, 0, 0.75);
    border: 1px solid rgba(255, 255, 255, 0.16);
    color: #f3f4f6;
    backdrop-filter: blur(8px);
    pointer-events: none;
  }}

  .badge-left {{ left: 14px; }}
  .badge-right {{ right: 14px; }}

  /* BENTO HARDWARE GRID */
  .bento {{
    display: grid;
    grid-template-columns: repeat(12, 1fr);
    gap: 1.35rem;
  }}

  .span-7 {{ grid-column: span 7; }}
  .span-5 {{ grid-column: span 5; }}
  .span-6 {{ grid-column: span 6; }}
  .span-12 {{ grid-column: span 12; }}

  @media (max-width: 860px) {{
    .span-7, .span-5, .span-6, .span-12 {{ grid-column: span 12; }}
    .hero-img {{ object-position: 78% center; opacity: 0.72; }}
  }}

  .stat-big {{
    font-size: 2.3rem;
    font-weight: 700;
    letter-spacing: -0.03em;
    color: var(--cyan);
    margin-bottom: 0.35rem;
  }}

  /* SOFTWARE & COMMANDS */
  .sw-block {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 24px;
    padding: 2.25rem;
    margin-bottom: 1.75rem;
  }}

  .sw-header {{
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: baseline;
    gap: 0.75rem;
    margin-bottom: 1rem;
  }}

  .sw-header h3 {{
    font-size: 1.45rem;
    font-weight: 650;
    letter-spacing: -0.02em;
  }}

  .tag {{
    font-size: 0.76rem;
    font-weight: 600;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    padding: 0.3rem 0.7rem;
    border-radius: 8px;
    background: rgba(92, 225, 230, 0.12);
    color: var(--cyan);
    border: 1px solid rgba(92, 225, 230, 0.25);
  }}

  .cmd-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(175px, 1fr));
    gap: 0.7rem;
    margin-top: 1.35rem;
  }}

  .cmd {{
    background: var(--surface-2);
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 12px;
    padding: 0.65rem 0.85rem;
    font-size: 0.86rem;
    color: #d1d5db;
  }}

  .cmd code {{
    font-family: "SF Mono", ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    color: var(--cyan);
    font-weight: 600;
    margin-right: 0.35rem;
  }}

  .dos-split {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
    gap: 1.25rem;
    margin-top: 1.35rem;
  }}

  .dos-col {{
    background: var(--surface-2);
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 16px;
    padding: 1.25rem;
  }}

  .dos-col h4 {{
    font-size: 0.82rem;
    text-transform: uppercase;
    letter-spacing: 0.12em;
    color: var(--cyan);
    margin-bottom: 0.75rem;
  }}

  .dos-list {{
    display: flex;
    flex-wrap: wrap;
    gap: 0.5rem;
  }}

  .dos-chip {{
    font-family: "SF Mono", ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    font-size: 0.82rem;
    padding: 0.32rem 0.65rem;
    border-radius: 8px;
    background: rgba(255, 255, 255, 0.05);
    border: 1px solid rgba(255, 255, 255, 0.1);
    color: #f3f4f6;
  }}

  .lang-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
    gap: 1rem;
    margin-top: 1.25rem;
  }}

  .lang-item {{
    background: var(--surface-2);
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 16px;
    padding: 1.2rem;
  }}

  .lang-item strong {{
    display: block;
    color: #fff;
    font-size: 1.02rem;
    margin-bottom: 0.35rem;
  }}

  .lang-item span {{
    font-size: 0.9rem;
    color: var(--muted);
  }}

  .toolchain-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
    gap: 1.5rem;
    margin-top: 1.75rem;
  }}

  .link-inline {{
    color: var(--cyan);
    text-decoration: none;
    border-bottom: 1px solid rgba(92, 225, 230, 0.4);
  }}

  .link-inline:hover {{
    border-bottom-color: var(--cyan);
  }}

  /* OPEN SOURCE FOOTER */
  .oss-metrics {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
    gap: 1.25rem;
    margin: 2.5rem 0;
  }}

  .metric {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 20px;
    padding: 1.65rem;
  }}

  .metric-val {{
    font-size: 2rem;
    font-weight: 700;
    letter-spacing: -0.03em;
    color: #fff;
    margin-bottom: 0.25rem;
  }}

  .metric-lbl {{
    font-size: 0.9rem;
    color: var(--muted);
  }}

  .cta-bar {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 1.5rem;
    background: linear-gradient(135deg, rgba(92, 225, 230, 0.12), rgba(59, 130, 246, 0.08));
    border: 1px solid rgba(92, 225, 230, 0.3);
    border-radius: 24px;
    padding: 2rem 2.25rem;
  }}

  .cta-btn {{
    display: inline-block;
    padding: 0.85rem 1.6rem;
    border-radius: 999px;
    background: #f5f5f7;
    color: #000;
    font-weight: 600;
    font-size: 0.95rem;
    text-decoration: none;
    transition: transform 0.2s ease, background 0.2s ease;
  }}

  .cta-btn:hover {{
    transform: translateY(-2px);
    background: #ffffff;
  }}

  .closing {{
    text-align: center;
    padding: 3.5rem 2rem 4.5rem;
    color: #6b7280;
    font-size: 0.88rem;
  }}

  .reveal {{
    opacity: 0;
    transform: translateY(22px);
    transition: opacity 0.7s ease, transform 0.7s ease;
  }}

  .reveal.visible {{
    opacity: 1;
    transform: translateY(0);
  }}
</style>
</head>
<body>

  <!-- HERO -->
  <section class="hero" id="hero">
    <div class="hero-stage">
      <div class="hero-media-wrap" id="hero-tilt">
        <img class="hero-img" src="{hero_uri}" alt="AIM-65 NEO 65C816 educational computer circuit board" />
        <canvas id="lightning-canvas"></canvas>
        <div class="hero-scrim"></div>
      </div>
    </div>

    <div class="hero-content">
      <div class="hero-copy">
        <div class="eyebrow"><span class="eyebrow-dot"></span> AIM-65 NEO &bull; 2026 Edition</div>
        <h1>Silicon.<br/>Understood.</h1>
        <p class="hero-sub">The legendary AIM-65, reimagined for the 65C816 era.</p>
        <p class="hero-lead">
          Built for educators, students, and vintage computing enthusiasts who want transparent access to how a computer works—one instruction, one bus cycle, and one register at a time.
        </p>
        <div class="hero-pills">
          <span class="pill">W65C816S 16-Bit Core</span>
          <span class="pill">Single-Step Cycle Control</span>
          <span class="pill">2 MB SRAM &bull; 512 KB Flash</span>
          <span class="pill">100% Open Source</span>
        </div>
      </div>
    </div>
  </section>

  <!-- EDUCATIONAL VISION -->
  <section class="container reveal">
    <div class="section-kicker">Why AIM-65 NEO</div>
    <h2>No black boxes. Just pure architecture.</h2>
    <p class="section-intro">
      Modern computers hide their inner workings behind layers of abstraction. The AIM-65 NEO strips away the mystery while keeping the classic Rockwell AIM-65 spirit alive—giving classrooms and retro-hardware builders direct visibility into address lines, data buses, and machine code.
    </p>
    <div class="grid-3">
      <div class="card">
        <h3>Cycle-by-Cycle Insight</h3>
        <p>Freeze execution with hardware single-step controls, inspect address and data buses live, and trace CPU behavior down to individual clock edges.</p>
      </div>
      <div class="card">
        <h3>True Bare-Metal Assembly</h3>
        <p>Enter mnemonics directly into memory, disassemble 6502 and 65C816 code on the fly, and watch registers change after every instruction.</p>
      </div>
      <div class="card">
        <h3>Heritage Meets Modern I/O</h3>
        <p>Largely compatible with the venerable AIM-65 ecosystem, enhanced with megabytes of RAM, Flash storage, SD-DOS, and USB/microcontroller bridges.</p>
      </div>
    </div>
  </section>

  <hr class="section-divider" />

  <!-- HARDWARE -->
  <section class="container reveal">
    <div class="section-kicker">Hardware Architecture</div>
    <h2>Classic 6502 DNA. Modern silicon muscle.</h2>
    <p class="section-intro">
      Every subsystem on the AIM-65 NEO board is laid out cleanly for probing, learning, and hardware experimentation.
    </p>

    <!-- INTERACTIVE 3D vs TRACE INSPECTOR -->
    <div class="inspector-wrap">
      <div class="inspector-header">
        <span class="inspector-title">Interactive Board Inspector &mdash; AIM-65 NEO Rev A (2026)</span>
        <span class="inspector-hint">&larr; Drag slider to compare 3D Assembly &amp; KiCAD Copper Routing &rarr;</span>
      </div>
      <div class="compare-box" id="compare-box">
        <img src="{pcb_traces_uri}" alt="AIM-65 NEO KiCAD PCB copper trace routing" />
        <div class="compare-overlay" id="compare-overlay">
          <img src="{pcb_3d_uri}" alt="AIM-65 NEO 3D PCB render" />
        </div>
        <div class="compare-divider" id="compare-divider">
          <div class="compare-handle">&harr;</div>
        </div>
        <span class="compare-badge badge-left">3D Assembly</span>
        <span class="compare-badge badge-right">KiCAD Copper Routing</span>
      </div>
    </div>

    <div class="bento">
      <div class="card span-7">
        <div class="stat-big">W65C816S</div>
        <h3>16-Bit Power, 100% 6502 Compatible</h3>
        <p>Starts in classic 8-bit 6502 emulation mode to run vintage AIM-65 code natively, then switches seamlessly into full 16-bit registers and 24-bit linear addressing.</p>
      </div>
      <div class="card span-5">
        <div class="stat-big">2 MB + 512 KB</div>
        <h3>Zero-Wait Static RAM &amp; Flash</h3>
        <p>2 MB of fast static RAM provides generous headroom for native compilers and large datasets, paired with 512 KB of non-volatile Flash holding the OS and resident languages.</p>
      </div>
      <div class="card span-6">
        <div class="stat-big">CPLD</div>
        <h3>Programmable Glue Logic in Verilog</h3>
        <p>An onboard CPLD handles address decoding, banking, and bus timing—doubling as a hands-on lab for students learning Verilog and digital hardware design.</p>
      </div>
      <div class="card span-6">
        <div class="stat-big">Teensy &amp; RP2040</div>
        <h3>Modern Co-Processors &amp; Connectivity</h3>
        <p>Integrated Teensy 4.1 and RP2040 interfaces bridge classic parallel buses to modern USB, UART, storage, and custom peripheral expansion.</p>
      </div>
    </div>
  </section>

  <hr class="section-divider" />

  <!-- SOFTWARE -->
  <section class="container reveal">
    <div class="section-kicker">Resident Firmware &amp; Toolchains</div>
    <h2>From bare-metal opcodes to native Fortran 77.</h2>
    <p class="section-intro">
      Boot straight into the modernized Monitor kernel, explore classic languages stored in Flash, or compile structured code with C and native Fortran.
    </p>

    <!-- MONITOR -->
    <div class="sw-block">
      <div class="sw-header">
        <h3>Modernized Monitor Kernel &amp; Screen Editor</h3>
        <span class="tag">65C816 Extended</span>
      </div>
      <p style="color: var(--muted);">
        Updated to drive the new hardware while staying faithful to AIM-65 muscle memory. Mnemonic entry and disassembly now support the full <strong>65C816 instruction set</strong>, paired with the original <strong>NMOS 6502 2-pass assembler</strong> and a fast <strong>nano-like full-screen editor</strong>.
      </p>
      <div class="cmd-grid">
        <div class="cmd"><code>M</code> Display memory</div>
        <div class="cmd"><code>/</code> Alter memory</div>
        <div class="cmd"><code>I</code> Mnemonic entry (65C816)</div>
        <div class="cmd"><code>K</code> Disassemble (65C816)</div>
        <div class="cmd"><code>R</code> Display registers</div>
        <div class="cmd"><code>A/X/Y/P/S</code> Alter registers</div>
        <div class="cmd"><code>G</code> Execute program</div>
        <div class="cmd"><code>T / Z</code> Trace &amp; single-step</div>
        <div class="cmd"><code>B</code> Set / clear breakpoints</div>
        <div class="cmd"><code>E</code> Nano-like screen editor</div>
        <div class="cmd"><code>N</code> 2-pass 6502 assembler</div>
        <div class="cmd"><code>&gt;</code> Enter SD-DOS shell</div>
      </div>
    </div>

    <!-- SD-DOS -->
    <div class="sw-block">
      <div class="sw-header">
        <h3>SD-DOS Storage Operating System</h3>
        <span class="tag">MS-DOS Workflow &bull; Linux-Style Commands</span>
      </div>
      <p style="color: var(--muted);">
        Organizes programs and data on FAT16 SD cards with an approachable MS-DOS drive workflow and clean Linux-inspired command names.
      </p>
      <div class="dos-split">
        <div class="dos-col">
          <h4>Built-In Kernel Commands</h4>
          <div class="dos-list">
            <span class="dos-chip">ls</span>
            <span class="dos-chip">cd</span>
            <span class="dos-chip">pwd</span>
            <span class="dos-chip">mkdir</span>
            <span class="dos-chip">rmdir</span>
            <span class="dos-chip">rm</span>
            <span class="dos-chip">cp</span>
            <span class="dos-chip">mv</span>
            <span class="dos-chip">cat</span>
            <span class="dos-chip">load</span>
            <span class="dos-chip">save</span>
            <span class="dos-chip">run</span>
          </div>
        </div>
        <div class="dos-col">
          <h4>Add-On Disk Utilities</h4>
          <div class="dos-list">
            <span class="dos-chip">edit</span>
            <span class="dos-chip">hexdump</span>
            <span class="dos-chip">fort</span>
            <span class="dos-chip">asm</span>
            <span class="dos-chip">info</span>
            <span class="dos-chip">date</span>
            <span class="dos-chip">help</span>
          </div>
        </div>
      </div>
    </div>

    <!-- LEGACY LANGUAGES -->
    <div class="sw-block">
      <div class="sw-header">
        <h3>Classic Legacy Languages in Flash</h3>
        <span class="tag">Authentic Behavior Preserved</span>
      </div>
      <p style="color: var(--muted);">
        All classic AIM-65 languages reside directly in onboard Flash—adapted cleanly to the modernized Monitor kernel while preserving their original syntax, feel, and user experience.
      </p>
      <div class="lang-grid">
        <div class="lang-item">
          <strong>Microsoft BASIC</strong>
          <span>The iconic 8 KB floating-point interpreter, ready at power-on for immediate interactive coding.</span>
        </div>
        <div class="lang-item">
          <strong>fig-FORTH + Mathpack</strong>
          <span>Interactive threaded stack language bundled with the floating-point Mathpack extension.</span>
        </div>
        <div class="lang-item">
          <strong>PL/65</strong>
          <span>Rockwell's high-level systems language designed specifically for structured 6502 programming.</span>
        </div>
        <div class="lang-item">
          <strong>Instant Pascal</strong>
          <span>Interactive educational Pascal environment for teaching structured algorithms on bare metal.</span>
        </div>
      </div>
    </div>

    <!-- C & FORTRAN -->
    <div class="toolchain-grid">
      <div class="card">
        <div class="section-kicker">Cross-Development</div>
        <h3>Calypsi C Toolchain</h3>
        <p style="margin-bottom: 0.85rem;">
          Build modern 65C816 applications on your workstation using the <a class="link-inline" href="https://www.calypsi.cc/" target="_blank" rel="noopener">Calypsi 65816 C Compiler &amp; Linker</a>—with special thanks to the Calypsi project for a world-class 65816 toolchain.
        </p>
        <p>
          We provide the complete <strong>AIM-65 NEO C-library (<code>libaim65neo</code>)</strong> and linker scripts required for embedded I/O, SD-DOS file access, and bare-metal apps.
        </p>
      </div>

      <div class="card">
        <div class="section-kicker">Native On-Target Compiler</div>
        <h3>ANSI Fortran 77 (In C Source)</h3>
        <p style="margin-bottom: 0.85rem;">
          Compile real scientific and numerical programs directly on the AIM-65 NEO. Implements ANSI Fortran 77 (omitting only legacy tape-era constructs such as <code>EQUIVALENCE</code>, alternate <code>RETURN</code>, and complex-number primitives), with full compiler C source included.
        </p>
        <p>
          <strong>Why Fortran over BASIC?</strong> True native 65C816 code generation, lexical scoping, typed arrays, structured subroutines, and dramatic speed gains over interpreted BASIC.
        </p>
      </div>
    </div>
  </section>

  <hr class="section-divider" />

  <!-- OPEN SOURCE & TESTING -->
  <section class="container reveal">
    <div class="section-kicker">100% Open Source &amp; Verified</div>
    <h2>Every schematic, gate, and instruction is open.</h2>
    <p class="section-intro">
      Explore the complete hardware and software stack on GitHub—and run the entire AIM-65 NEO operating system, languages, and compilers on your laptop even before building the board.
    </p>

    <div class="oss-metrics">
      <div class="metric">
        <div class="metric-val">KiCAD + Verilog</div>
        <div class="metric-lbl">Full PCB schematics, layout files, and CPLD Verilog RTL sources</div>
      </div>
      <div class="metric">
        <div class="metric-val">1 Makefile</div>
        <div class="metric-lbl">Unified top-level build for ROMs, SD images, tools, and compilers</div>
      </div>
      <div class="metric">
        <div class="metric-val">65C816 Sim</div>
        <div class="metric-lbl">Cycle-accurate AIM-65 NEO simulator to run everything without hardware</div>
      </div>
      <div class="metric">
        <div class="metric-val">~300 Tests</div>
        <div class="metric-lbl">Automated functional test suite validating ROMs, SD-DOS, and Fortran</div>
      </div>
    </div>

    <div class="cta-bar">
      <div>
        <h3 style="font-size: 1.35rem; margin-bottom: 0.3rem;">Ready to inspect the circuits and code?</h3>
        <p style="color: var(--muted); font-size: 0.96rem;">Clone the repository, run <code>make test</code>, and boot the AIM-65 NEO simulator in seconds.</p>
      </div>
      <a class="cta-btn" href="https://github.com" target="_blank" rel="noopener">Explore on GitHub &rarr;</a>
    </div>
  </section>

  <footer class="closing">
    AIM-65 NEO &bull; Open-Source 65C816 Educational Computer &bull; Hardware &amp; Software Documentation
  </footer>

<script>
  // 1. Subtle interactive mouse micro-tilt on hero image
  (function() {{
    const hero = document.getElementById('hero');
    const tilt = document.getElementById('hero-tilt');
    if (!hero || !tilt) return;
    hero.addEventListener('mousemove', (e) => {{
      const rect = hero.getBoundingClientRect();
      const nx = (e.clientX - rect.left) / rect.width - 0.5;
      const ny = (e.clientY - rect.top) / rect.height - 0.5;
      tilt.style.transform = `rotateY(${{nx * 2.4}}deg) rotateX(${{-ny * 2.0}}deg) scale(1.015)`;
    }});
    hero.addEventListener('mouseleave', () => {{
      tilt.style.transform = 'rotateY(0deg) rotateX(0deg) scale(1)';
    }});
  }})();

  // 2. Subtle electric arc & spark animation over CPU/CPLD region
  (function() {{
    const canvas = document.getElementById('lightning-canvas');
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    let w = 0, h = 0;

    function resize() {{
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      w = canvas.clientWidth;
      h = canvas.clientHeight;
      canvas.width = w * dpr;
      canvas.height = h * dpr;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }}
    resize();
    window.addEventListener('resize', resize);

    const sparks = Array.from({{ length: 24 }}, () => ({{
      x: 0.55 + Math.random() * 0.35,
      y: 0.25 + Math.random() * 0.45,
      vx: (Math.random() - 0.5) * 0.0005,
      vy: -0.0002 - Math.random() * 0.0004,
      r: 0.8 + Math.random() * 1.4,
      phase: Math.random() * Math.PI * 2
    }}));

    let arcTimer = 0;
    let currentArc = null;

    function buildBolt(x1, y1, x2, y2, displace) {{
      if (displace < 4) return [[x1, y1], [x2, y2]];
      const mx = (x1 + x2) * 0.5 + (Math.random() - 0.5) * displace;
      const my = (y1 + y2) * 0.5 + (Math.random() - 0.5) * displace;
      return [
        ...buildBolt(x1, y1, mx, my, displace * 0.52).slice(0, -1),
        ...buildBolt(mx, my, x2, y2, displace * 0.52)
      ];
    }}

    function spawnArc() {{
      const cx = w * (0.64 + (Math.random() - 0.5) * 0.08);
      const cy = h * (0.40 + (Math.random() - 0.5) * 0.08);
      const ex = cx + (Math.random() - 0.4) * (w * 0.14);
      const ey = cy + (Math.random() - 0.5) * (h * 0.14);
      currentArc = {{
        pts: buildBolt(cx, cy, ex, ey, 28),
        life: 1.0
      }};
    }}

    function frame(t) {{
      ctx.clearRect(0, 0, w, h);

      // Ambient drifting cyan particles
      for (const s of sparks) {{
        s.x += s.vx;
        s.y += s.vy;
        if (s.y < 0.15) {{ s.y = 0.72; s.x = 0.54 + Math.random() * 0.36; }}
        const alpha = 0.22 + 0.25 * Math.sin(t * 0.003 + s.phase);
        ctx.fillStyle = `rgba(110, 238, 255, ${{alpha}})`;
        ctx.beginPath();
        ctx.arc(s.x * w, s.y * h, s.r, 0, Math.PI * 2);
        ctx.fill();
      }}

      // Occasional delicate lightning discharge
      if (!currentArc && t > arcTimer) {{
        spawnArc();
        arcTimer = t + 2400 + Math.random() * 3200;
      }}

      if (currentArc) {{
        ctx.save();
        ctx.strokeStyle = `rgba(140, 245, 255, ${{currentArc.life * 0.75}})`;
        ctx.shadowColor = '#5ce1e6';
        ctx.shadowBlur = 14;
        ctx.lineWidth = 1.4;
        ctx.beginPath();
        currentArc.pts.forEach(([px, py], i) => {{
          if (i === 0) ctx.moveTo(px, py);
          else ctx.lineTo(px, py);
        }});
        ctx.stroke();
        ctx.restore();

        currentArc.life -= 0.065;
        if (currentArc.life <= 0) currentArc = null;
      }}

      requestAnimationFrame(frame);
    }}
    requestAnimationFrame(frame);
  }})();

  // 3. Interactive 3D Board vs KiCAD Copper Routing slider
  (function() {{
    const box = document.getElementById('compare-box');
    const overlay = document.getElementById('compare-overlay');
    const divider = document.getElementById('compare-divider');
    if (!box || !overlay || !divider) return;

    let dragging = false;
    function setPos(clientX) {{
      const rect = box.getBoundingClientRect();
      const pct = Math.max(4, Math.min(96, ((clientX - rect.left) / rect.width) * 100));
      overlay.style.clipPath = `inset(0 ${{100 - pct}}% 0 0)`;
      divider.style.left = `${{pct}}%`;
    }}

    box.addEventListener('pointerdown', (e) => {{
      dragging = true;
      box.setPointerCapture(e.pointerId);
      setPos(e.clientX);
    }});
    box.addEventListener('pointermove', (e) => {{
      if (dragging) setPos(e.clientX);
    }});
    box.addEventListener('pointerup', () => {{ dragging = false; }});
    box.addEventListener('pointercancel', () => {{ dragging = false; }});
  }})();

  // 4. Specular mouse highlight on cards & scroll reveal
  document.querySelectorAll('.card').forEach((card) => {{
    card.addEventListener('mousemove', (e) => {{
      const r = card.getBoundingClientRect();
      card.style.setProperty('--mx', `${{e.clientX - r.left}}px`);
      card.style.setProperty('--my', `${{e.clientY - r.top}}px`);
    }});
  }});

  const io = new IntersectionObserver((entries) => {{
    entries.forEach((entry) => {{
      if (entry.isIntersecting) entry.target.classList.add('visible');
    }});
  }}, {{ threshold: 0.12 }});
  document.querySelectorAll('.reveal').forEach((el) => io.observe(el));
</script>
</body>
</html>
"""

with open("aim65_neo_site.html", "w", encoding="utf-8") as f:
    f.write(html_template)

print("Generated aim65_neo_site.html, size:", len(html_template), "bytes")