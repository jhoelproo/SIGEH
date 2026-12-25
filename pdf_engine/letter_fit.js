/* Fits the receipt already loaded in the page to US Letter paper.
 *
 * With `layout` null it looks for the largest size that fits a single sheet:
 * first by scaling down, then also by tightening the spacing. It returns false
 * when neither is enough. With a layout it spreads the receipt over numbered
 * sheets using exactly that scale and spacing.
 */
({ side, edge, footer, minScale, layout }) => {
  const PX_PER_MM = 96 / 25.4;
  const sheetWidth = (215.9 - 2 * side) * PX_PER_MM;
  const sheetHeight = (279.4 - 2 * edge) * PX_PER_MM;
  const body = document.body;
  const receipt = document.querySelector('.page');
  const text = document.createRange();

  const overflows = (line) => {
    text.selectNodeContents(line);
    const style = getComputedStyle(line);
    const room = line.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
    const zoom = line.getBoundingClientRect().width / line.offsetWidth;
    return text.getBoundingClientRect().width > (room + 0.5) * zoom;
  };

  const shrinkLines = () => {
    for (const line of document.querySelectorAll('.fit-line')) {
      line.style.fontSize = '';
      let size = parseFloat(getComputedStyle(line).fontSize);
      const smallest = size / 2;
      while (overflows(line) && size > smallest) {
        size -= 0.5;
        line.style.fontSize = `${size}px`;
      }
    }
  };

  // Hairlines do not shrink with the rest, so the height is measured at the final scale.
  const apply = (scale, compact) => {
    body.classList.toggle('compact', compact);
    body.style.zoom = scale;
    body.style.width = `${sheetWidth / scale - 2}px`;
    shrinkLines();
    return receipt.getBoundingClientRect().height <= sheetHeight - 3;
  };

  const fitOneSheet = () => {
    for (const compact of [false, true]) {
      if (apply(1, compact)) return true;
      let fits = Math.round(minScale * 100);
      if (!apply(fits / 100, compact)) continue;
      let tooBig = 100;
      while (tooBig - fits > 1) {
        const middle = (fits + tooBig) >> 1;
        if (apply(middle / 100, compact)) fits = middle;
        else tooBig = middle;
      }
      apply(fits / 100, compact);
      return true;
    }
    return false;
  };

  const oneSheet = layout ? false : fitOneSheet();
  if (layout) apply(layout.scale, layout.compact);
  body.style.width = '';

  const font = 'font: 7pt Arial, sans-serif; color: #3d5d8d; vertical-align: top; padding-top: 1.5mm';
  const footerText = JSON.stringify(receipt.dataset.footer.replace(/\s+/g, ' '));
  const numbered = `
    @bottom-left { content: ${footerText}; text-align: left; ${font}; }
    @bottom-right { content: "Página " counter(page) " de " counter(pages); text-align: right; ${font}; }`;
  let paper = document.getElementById('letter-paper');
  if (!paper) {
    paper = document.createElement('style');
    paper.id = 'letter-paper';
    document.head.append(paper);
  }
  paper.textContent = `@page {
    size: 8.5in 11in;
    margin: ${edge}mm ${side}mm ${oneSheet ? edge : footer}mm;
    ${oneSheet ? '' : numbered}
  }`;
  return oneSheet;
}
