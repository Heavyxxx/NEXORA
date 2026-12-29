/** La barra del teléfono toma el color de lo que hay justo debajo, para que la app se vea en pantalla completa.
    Se mira la pantalla en vez de anotar colores: así vale para los dos modos, la portada, el archivo y las ventanas. */
const canvas = document.createElement("canvas");
canvas.width = canvas.height = 1;
const brush = canvas.getContext("2d", { willReadFrequently: true });

function colorOnTop(): string | null {
  if (!brush) return null;
  const layers: string[] = [getComputedStyle(document.body).getPropertyValue("--bg").trim()];
  // De abajo hacia arriba, solo lo que está fijo en el borde: lo que se desplaza no debe cambiar la barra.
  for (const e of document.elementsFromPoint(innerWidth / 2, 1).reverse()) {
    const style = getComputedStyle(e);
    if (style.position === "fixed" || style.position === "sticky") layers.push(style.backgroundColor);
  }
  brush.clearRect(0, 0, 1, 1);
  for (const color of layers) {
    brush.fillStyle = color;
    brush.fillRect(0, 0, 1, 1);
  }
  const [r, g, b] = brush.getImageData(0, 0, 1, 1).data;
  return `#${[r, g, b].map((x) => x.toString(16).padStart(2, "0")).join("")}`;
}

export function followScreen() {
  const meta = document.querySelector<HTMLMetaElement>('meta[name="theme-color"]');
  if (!meta) return;
  let timer = 0;
  const paint = () => {
    timer = 0;
    const color = colorOnTop();
    if (color && meta.content !== color) meta.content = color;
  };
  const soon = () => {
    timer ||= window.setTimeout(paint, 60);
  };
  // Cambio de modo, de pantalla o una ventana que se abre o se cierra. El segundo vistazo espera a que termine la animación.
  let last = 0;
  const changed = () => {
    soon();
    clearTimeout(last);
    last = window.setTimeout(paint, 450);
  };
  new MutationObserver(changed).observe(document.documentElement, { attributeFilter: ["data-theme"] });
  new MutationObserver(changed).observe(document.body, { childList: true, subtree: true });
  changed();
}
