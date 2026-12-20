// One exact, opt-out-only button in one visible survey invitation.
// Never turn stored text into executable code or a selector.
(url, label, checkOnly, picked = null) => {
  if (location.href !== url) return "navigated";
  const norm = s => (s || "").replace(/\s+/g, " ").trim().replace(/[,!.]+/g, "").toLowerCase();
  const shown = el => {
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0 && r.bottom > 0 && r.right > 0 &&
      r.top < innerHeight && r.left < innerWidth &&
      !el.closest('[hidden],[inert],[aria-hidden=true]') &&
      el.checkVisibility({checkOpacity:true, checkVisibilityCSS:true});
  };
  const dialogs = 'dialog[open],[role=dialog],[role=alertdialog],[aria-modal=true]';
  const selector = dialogs + ',[id*=survey i],[class*=survey i],[class*=modal i],[class*=overlay i],[id*=QSI],[class*=QSI]';
  const invite = /\b(survey|questionnaire|spørreundersøkelse|brukerundersøkelse|give us feedback|tell us about your visit|rate your experience|provide feedback)\b/i;
  const excluded = /\b(cookies?|consent|privacy settings|password|sign in|log in|payment|delete|recaptcha|informasjonskapsler|samtykke|passord|logg inn)\b/i;
  // Inline buttons often touch the preceding text in innerText.
  const invitation = el => {
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    const words = [];
    while (walker.nextNode()) {
      const parent = walker.currentNode.parentElement;
      if (!parent.closest('button,[role=button],a,style,script') && shown(parent))
        words.push(walker.currentNode.textContent);
    }
    return words.join(" ");
  };
  const panels = [...document.querySelectorAll(selector)].filter(el =>
    (el.matches(dialogs) || ['fixed','sticky'].includes(getComputedStyle(el).position)) &&
    shown(el) && !excluded.test(el.innerText) &&
    !el.closest('form') && !el.querySelector('input:not([type=hidden]),textarea,select,[contenteditable=true]')).filter(el => {
      const text = invitation(el);
      return invite.test(text) && !excluded.test(text);
    });
  const unique = panels.filter(el => !panels.some(other => other !== el && el.contains(other)));
  if (!unique.length) return "absent";
  if (checkOnly || unique.length !== 1) return "blocked";
  const matches = [...unique[0].querySelectorAll('button,[role=button]')].filter(b => {
    if (!shown(b) || b.closest('form,a,[disabled],[aria-disabled=true],[inert]') ||
        b.form || b.isContentEditable || b.matches('[formaction],[href],[download]') ||
        b.querySelector('a,input,button') || b.closest(dialogs) && !b.closest(dialogs).contains(unique[0]))
      return false;
    const names = [b.innerText, b.getAttribute('aria-label')].map(norm).filter(Boolean);
    return names.length && names.every(n => n === norm(label));
  });
  if (matches.length !== 1) return "blocked";
  const button = matches[0], rect = button.getBoundingClientRect();
  if (!button.contains(document.elementFromPoint(rect.x + rect.width/2, rect.y + rect.height/2)))
    return "blocked";
  if (picked) return button.contains(picked) ? "selected" : "blocked";
  button.click();
  return "clicked";
}
