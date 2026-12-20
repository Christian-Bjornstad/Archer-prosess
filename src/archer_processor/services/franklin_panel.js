// Capture a single rendering of the section, including the animated graph.
// Gray zero-height bars are also used for individual missing scores.
el => {
  const visible = node => {
    const style = getComputedStyle(node);
    return node.getClientRects().length && style.visibility === 'visible' && style.opacity !== '0';
  };
  const text = el.innerText.trim();
  const busy = [...el.querySelectorAll(
    '[aria-busy=true], [role=progressbar], mat-spinner, mat-progress-spinner, mat-progress-bar, ' +
    '.spinner, .loading, .skeleton, .shimmer, gnx-loader'
  )].some(visible);
  if (!visible(el) || busy || el.matches('[aria-busy=true]') ||
      /^(loading\b|please wait\b|calculating\b|something went wrong|failed to load)/im.test(text) ||
      document.fonts.status === 'loading') return null;

  const graphs = [...el.querySelectorAll('gnx-graph-widget')].filter(visible);
  const empty = /^(?:no (?:prediction(?:s| scores?)?|population (?:frequencies|data)|data)(?: (?:is |are )?(?:available|found))?|not applicable)\.?$/im.test(text);
  if (!graphs.length && !empty) return null;
  const bars = [];
  let hasValues = false;
  let allUnavailable = true;
  for (const graph of graphs) {
    const columns = [...graph.querySelectorAll('.widget-data-column')].filter(visible);
    if (!columns.length) return null;
    for (const column of columns) {
      const bar = column.querySelector('.widget-data-column-bar');
      const label = column.querySelector('.widget-data-column-info')?.innerText.trim();
      if (!bar || !label || !visible(bar)) return null;
      const value = column.querySelector('.widget-data-column-value')?.innerText.trim();
      if (value !== 'N/A') allUnavailable = false;
      const rect = bar.getBoundingClientRect();
      const style = getComputedStyle(bar);
      bars.push([label, bar.className, rect.x, rect.y, rect.height, rect.width, style.backgroundColor]);
      if (!bar.classList.contains('gray') && rect.height > 0) hasValues = true;
    }
  }
  const root = el.getBoundingClientRect();
  const descendants = [el, ...el.querySelectorAll('*')]
    .map(node => node.getBoundingClientRect())
    .filter(rect => rect.width > 0 && rect.height > 0);
  return {
    text, bars, x:root.x, y:root.y, scrollX, scrollY,
    width: Math.max(el.scrollWidth, ...descendants.map(rect => rect.right - root.left)),
    height: Math.max(el.scrollHeight, ...descendants.map(rect => rect.bottom - root.top)),
    // All-N/A population graphs occur for rare variants. They also appear
    // transiently before the first values arrive.
    pending: !hasValues && !empty, allUnavailable
  };
}
