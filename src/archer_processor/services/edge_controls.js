function controlPage(url, op, value) {
  if (location.href !== url) return "navigated";
  const visible = el => {
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility === "visible"
      && !el.closest('[hidden],[inert],[aria-hidden=true]') && getComputedStyle(el).opacity !== "0";
  };
  const name = el => (el.getAttribute("aria-label") || el.innerText || "").trim().replace(/\s+/g," ");
  const enabled = el => visible(el) && !el.closest('a,form,[disabled],[aria-disabled=true],[formaction]')
      && !el.form && !el.isContentEditable;
  if (op === "reject" || op === "banner") {
    const bannerSelector = '[role=dialog],[aria-modal=true],[role=alertdialog],[id*=cookie i],[class*=cookie i],[id*=consent i],[class*=consent i],#onetrust-banner-sdk,#onetrust-consent-sdk';
    const containers = [...document.querySelectorAll(bannerSelector)].filter(el =>
      visible(el) && /\b(cookies?|informasjonskapsler|personvernvalg|tracking technologies)/i.test(el.innerText)
      && (el.matches('[role=dialog],[aria-modal=true],[role=alertdialog],#onetrust-banner-sdk') ||
          ["fixed","sticky"].includes(getComputedStyle(el).position)));
    const buttons = [...new Set(containers.flatMap(el => [...el.querySelectorAll('button,[role=button]')]))]
      .filter(enabled);
    if (!containers.length) return "absent";
    if (op === "banner") return "present";
    const allowed = /^(?:reject(?: all(?: cookies)?| optional(?: cookies)?| non-essential cookies)?|decline(?: all(?: cookies)?| optional cookies)?|necessary (?:cookies )?only|only (?:necessary|essential)(?: cookies)?|use (?:necessary|essential) cookies only|avvis (?:alle|valgfrie)(?: informasjonskapsler| cookies)?|(?:kun|bare) nødvendige(?: informasjonskapsler| cookies)?|avslå alle)$/i;
    const matches = buttons.filter(b => allowed.test(name(b)) &&
      (!b.innerText.trim() || allowed.test(b.innerText.trim().replace(/\s+/g," "))));
    if (!matches.length && !value) {
      const manage = /^(?:manage (?:cookie )?(?:preferences|options|settings)|cookie settings|administrer (?:valg|informasjonskapsler)|innstillinger for informasjonskapsler)$/i;
      const choices = buttons.filter(b => manage.test(name(b)) &&
        (!b.innerText.trim() || manage.test(b.innerText.trim().replace(/\s+/g," "))));
      if (choices.length === 1) {
        choices[0].click();
        return (async () => {
          for (let n=0;n<12;n++) {
            await new Promise(done=>setTimeout(done,150));
            const state = controlPage(url,"reject",true);
            if (state === "clicked" || state === "navigated") return state;
          }
          return "ambiguous";
        })();
      }
    }
    if (matches.length !== 1) return "ambiguous";
    matches[0].click();
    return "clicked";
  }
  const selector = 'details > summary,button[aria-expanded][aria-controls],[role=tab][aria-selected][aria-controls]';
  const control = el => {
    if (!enabled(el) || el.closest('nav,footer,[role=dialog],[aria-modal=true],[role=menu]')) return null;
    const label = name(el);
    if (!/^[\p{L}\p{N}_][\p{L}\p{N}_ .,:()&/+'’–-]{0,69}$/u.test(label)) return null;
    if (el.matches('details > summary')) return {el,label,kind:"panel",active:el.parentElement.open};
    const target = document.getElementById(el.getAttribute("aria-controls"));
    if (!target || target.matches('form,dialog,nav,[role=menu],[role=dialog]')) return null;
    const tab = el.matches('[role=tab]');
    const state = el.getAttribute(tab ? "aria-selected" : "aria-expanded");
    if (!["true","false"].includes(state)) return null;
    return {el,label,kind:tab?"tab":"panel",active:state === "true"};
  };
  const controls = () => [...document.querySelectorAll(selector)].map(control).filter(Boolean);
  if (op === "identify") {
    const el = value.closest(selector);
    const c = el && control(el);
    if (!c) return null;
    return [c.kind === "tab" ? "tab" : c.active ? "close" : "open", c.label];
  }
  const [action, label] = value;
  if (action === "wait") {
    const fields = document.querySelectorAll('h1,h2,h3,h4,h5,h6,[role=heading],label,th,dt,summary,[role=tab],button');
    return [...fields].some(el => visible(el) && name(el) === label) ? "ready" : "missing";
  }
  const matches = controls().filter(c => c.label === label && c.kind === (action === "tab" ? "tab" : "panel"));
  if (matches.length !== 1) return matches.length ? "ambiguous" : "missing";
  const c = matches[0];
  if (c.active === (action !== "close")) return "ready";
  if (op !== "apply") return "waiting";
  c.el.click();
  return "clicked";
}
