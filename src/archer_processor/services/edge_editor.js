(config, sections, control, survey) => {
  const {url, source, number, maxSteps} = config;
  if (location.href !== url || document.getElementById("vpm-edge-editor")) return false;
  const host = document.createElement("aside");
  host.id = "vpm-edge-editor";
  host.style.cssText = "all:initial!important;position:fixed!important;inset:0!important;display:block!important;pointer-events:none!important;z-index:2147483647!important";
  host.addEventListener("click", e => e.stopPropagation());
  document.body.append(host);
  const root = host.attachShadow({mode:"open"});
  const make = (parent, tag, style, text="") => {
    const el = document.createElement(tag);
    el.style.cssText = style;
    el.textContent = text;
    parent.append(el);
    return el;
  };
  const rect = color => make(root,"div","display:none;position:fixed;pointer-events:none;box-sizing:border-box;border-radius:4px;border:3px solid "+color+";background:"+color+"18");
  const mark = rect("#148055"), hover = rect("#087ea4");
  const panel = make(root,"section","max-height:calc(100vh - 28px);pointer-events:auto;box-sizing:border-box;position:fixed;right:14px;bottom:14px;width:min(352px,95vw);background:#fff;border:1px solid #bad5de;box-shadow:0 5px 28px #0b2f4340;border-radius:12px;font:14px/1.45 system-ui;color:#163445;overflow:auto");
  const rowStyle = "display:flex;gap:6px;align-items:center;flex-wrap:wrap";
  const title = make(panel,"div",rowStyle+";padding:10px 14px;background:#0b2f43;color:white");
  make(title, "strong", "flex:1", "VPM   /   "+source+"   /   Bilde "+number);
  function button(row, id, text, run) {
    const b = make(row,"button","font:600 13px system-ui;border-radius:6px;border:1px solid #c6dae1;background:white;color:#12394c;padding:8px 10px;cursor:pointer",text);
    b.id = id;
    b.type = "button";
    b.onclick = run;
    return b;
  }
  button(title,"move","Flytt",()=>{
    const up = panel.style.bottom === "14px";
    panel.style.top = up ? "14px" : "auto";
    panel.style.bottom = up ? "auto" : "14px";
  });
  const body = make(panel,"div","display:grid;gap:10px;padding:14px");
  const modes = make(body,"div",rowStyle);
  const areaButton = button(modes,"area","Utsnitt",()=>switchMode(false));
  const stepButton = button(modes,"step","Fane eller felt",()=>switchMode(true));
  let paused = false;
  const pause = button(modes,"pause","Pause",()=>{
    if (busy) return;
    paused = !paused;
    pause.textContent = paused ? "Fortsett" : "Pause";
    pause.setAttribute("aria-pressed",String(paused));
    areaButton.disabled = stepButton.disabled = cookie.disabled = paused;
    cached = null;
    clicks = [];
    cursor = 0;
    switchMode(stepMode);
  });
  const cookie = button(body,"cookie","Avvis valgfrie informasjonskapsler",async ()=>{
    if (busy) return;
    busy = true;
    refresh();
    const result = await control(url, "reject");
    busy = false;
    refresh();
    if (result === "absent" || result === "clicked") {
      reject = true;
      cookie.textContent = "Avvis valgfrie · aktiv";
      info.textContent = result === "clicked" ? "Avvist." : "Brukes hvis banneret vises.";
    } else info.textContent = "Fant ingen entydig avvisningsknapp.";
  });
  let selection = "";
  const rememberSurvey = button(body,"remember-survey","",()=>{
    if (selection && !paused && !busy) finish({command:"survey", label:selection});
  });
  rememberSurvey.hidden = true;
  const list = make(body,"div","max-height:112px;overflow:auto;font-size:13px;white-space:pre-line;overflow-wrap:anywhere;color:#35576a");
  const info = make(body,"div","min-height:2.8em");
  const size = make(body,"div",rowStyle);
  const larger = button(size,"larger","Større felt",()=>resize(1));
  const smaller = button(size,"smaller","Mindre felt",()=>resize(-1));
  const history = [];
  function remember() {
    history.push(keys.slice());
    if (history.length > 30) history.shift();
  }
  const undo = button(size,"undo","Angre",()=>{
    if (!history.length) return;
    keys=history.pop(); clicks=[]; cursor=0;
    switchMode(false);
  });
  button(size,"clear","Fjern valg",()=>{
    if (keys.length) remember();
    keys=[]; clicks=[]; cursor=0; switchMode(false);
  });
  const next = button(body,"next","+ Neste bilde",()=>{
    refresh();
    if (!save.disabled && config.more) finish({command:"next",keys,steps,reject});
  });
  next.hidden = !config.more;
  const footer = make(body,"div",rowStyle+";border-top:1px solid #dde9ef;padding-top:10px");
  button(footer,"reset","Start på nytt",()=>finish({command:"reset"}));
  make(footer,"span","flex:1");
  button(footer,"cancel","Avbryt",()=>finish({command:"cancel"}));
  const save = button(footer,"save","Bruk",()=>{
    refresh();
    if (!save.disabled) finish({command:"apply",keys,steps,reject});
  });
  save.style.cssText += ";background:#087ea4;color:white;border-color:#087ea4";
  let steps = config.steps.slice(), keys = config.keys.slice(), reject = config.reject;
  let stepMode = false, busy = false, clicks = [], cursor = 0;
  const ac = new AbortController();
  const on = (type, listener) => window.addEventListener(type,listener,{capture:true,signal:ac.signal});
  function finish(result) {
    ac.abort();
    host.answer = result;
    panel.style.display = hover.style.display = mark.style.display = "none";
  }
  let cached, lastRead = 0;
  function boxes(forHover=false) {
    if (forHover && cached && performance.now()-lastRead < 120) return cached;
    const raw = sections(false).boxes, seen = new Set(), unique = new Map();
    for (const b of raw) {
      if (seen.has(b.key)) unique.delete(b.key);
      else unique.set(b.key,b);
      seen.add(b.key);
    }
    cached = unique; lastRead=performance.now();
    return unique;
  }
  function paint(el,b) {
    if (!b) {el.style.display="none";return;}
    Object.assign(el.style,{display:"block",left:b.x+"px",top:b.y+"px",width:b.width+"px",height:b.height+"px"});
  }
  function targets(e, forHover=false) {
    const options = [...boxes(forHover).values()].filter(b=>b.x<=e.clientX && b.y<=e.clientY &&
      b.x+b.width>=e.clientX && b.y+b.height>=e.clientY);
    const distinct = new Map();
    for (const b of options) {
      const k = [b.x,b.y,b.width,b.height].join(",");
      if (!distinct.has(k) || b.key.startsWith("section.vpm-")) distinct.set(k,b);
    }
    return [...distinct.values()].sort((a,b)=>a.width*a.height-b.width*b.height);
  }
  function refresh() {
    rememberSurvey.hidden = true;
    selection = "";
    const layout = boxes(), parts = keys.map(k=>layout.get(k));
    const names = {open:"Åpne",close:"Lukk",tab:"Fane",wait:"Vent på"};
    list.textContent = steps.map(([kind,label],i)=>(i+1)+". "+((kind.startsWith("off:")?"Av · ":kind.startsWith("maybe:")?"Hvis synlig · ":"")+names[kind.split(":").pop()])+" · "+label).join("\n");
    list.hidden = !steps.length;
    cookie.textContent = reject ? "Avvis valgfrie · aktiv" : "Avvis valgfrie informasjonskapsler";
    let ok = false;
    paint(mark,null);
    if (!parts.length) info.textContent = "Klikk på én boks eller to ytterpunkter.";
    else if (parts.some(x=>!x)) info.textContent = "Boksen mangler. Velg på nytt.";
    else {
      const a = parts[0], b = parts.at(-1);
      const x = Math.min(a.x,b.x), y = Math.min(a.y,b.y);
      const width = Math.max(a.x+a.width,b.x+b.width)-x, height = Math.max(a.y+a.height,b.y+b.height)-y;
      paint(mark,{x,y,width,height});
      ok = width>=200 && width<=3000 && height>=80 && height<=4400 && a.y<=b.y;
      info.textContent = a.y>b.y ? "Velg øverste boks først." :
        ok ? Math.round(width)+" × "+Math.round(height)+(parts.length===1 ? " · Velg ev. sluttboks." : "") :
        width<200 || height<80 ? "For lite · velg Større felt eller en sluttboks." : "For stort · velg Mindre felt.";
    }
    mark.style.borderColor = ok ? "#148055" : "#bf5313";
    if (stepMode) info.textContent = "Klikk på en fane eller et felt som kan åpnes eller lukkes.";
    pause.disabled = busy;
    if (paused) {
      paint(mark,null);
      info.textContent = "Klikk på nettsiden uten opptak. Velg Fortsett når du er klar.";
    }
    next.disabled = save.disabled = paused || busy || !ok;
    next.style.opacity = save.disabled ? "0.45":"1";
    save.style.opacity = save.disabled ? "0.45":"1";
    undo.disabled = !history.length;
    larger.disabled = cursor+1>=clicks.length || !keys.length;
    smaller.disabled = cursor===0 || !keys.length;
    for (const b of [smaller,larger,undo]) b.style.opacity = b.disabled ? ".42":"1";
  }
  function switchMode(mode) {
    stepMode = mode;
    for (const b of [areaButton,stepButton]) {
      const active = (b===stepButton) === mode;
      b.style.background = active ? "#d9f1f6":"white";
      b.style.borderColor = active ? "#087ea4":"#c6dae1";
      b.setAttribute("aria-pressed", String(active));
    }
    size.style.display = paused || mode ? "none":"flex";
    hover.style.display="none";
    refresh();
  }
  function resize(delta) {
    remember();
    cursor+=delta;
    keys[keys.length-1]=clicks[cursor].key;
    if (keys.length===2 && keys[0]===keys[1]) keys.pop();
    refresh();
  }
  let frame;
  on("mousemove",e=>{
    cancelAnimationFrame(frame);
    frame=requestAnimationFrame(()=>{
      if (paused || e.target===host || busy || ac.signal.aborted) return paint(hover,null);
      if (!stepMode) return paint(hover,targets(e,true)[0]);
      const el = e.target.closest("summary,button,[role=tab]");
      paint(hover,el && control(url,"identify",el) ? el.getBoundingClientRect() : null);
    });
  });
  on("scroll",()=>{paint(hover,null);cancelAnimationFrame(frame);frame=requestAnimationFrame(refresh);});
  on("resize",refresh);
  on("click",async e=>{
    if (paused || e.target===host || (busy && !e.isTrusted)) return;
    e.preventDefault(); e.stopImmediatePropagation();
    if (busy || location.href!==url) return;
    if (!stepMode) {
      if (e.target.closest('button,[role=button]')) {
        const label = config.surveyLabels.find(name => survey(url,name,false,e.target)==="selected");
        if (label) {
          refresh();
          if (number !== 1 || history.length || steps.length !== config.steps.length || reject !== config.reject) {
            info.textContent = "Velg svaret i VPM under Spørreundersøkelse. Bruk Pause for å lukke nå.";
            return;
          }
          selection = label;
          rememberSurvey.textContent = "Husk «"+label+"» i "+source;
          rememberSurvey.hidden = false;
          info.textContent = "Tilbake til VPM med dette valget. Utsnittet beholdes.";
          return;
        }
      }
      clicks=targets(e); cursor=0;
      if (!clicks.length) { refresh(); info.textContent="Fant ingen entydig boks her.";return; }
      remember();
      const key=clicks[0].key;
      keys = keys.length===1 && keys[0]!==key ? [keys[0],key]:[key];
      refresh();
      return;
    }
    const step=control(url,"identify",e.target);
    if (!step) {info.textContent="Velg en fane eller et felt med visningsknapp.";return;}
    if (steps.length>=maxSteps) {info.textContent="Maks "+maxSteps+" trinn per bilde.";return;}
    busy=true; refresh();
    const status=control(url,"apply",step);
    for (let i=0;i<20 && status==="clicked" && control(url,"check",step)!=="ready";i++)
      await new Promise(done=>setTimeout(done,120));
    busy=false;
    if (control(url,"check",step)!=="ready") {refresh();info.textContent="Kunne ikke bekrefte trinnet.";return;}
    steps.push(step);
    switchMode(false);
  });
  switchMode(false);
  if (config.notice) info.textContent = config.notice;
  return true;
}
