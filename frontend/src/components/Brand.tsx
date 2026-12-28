/** Logo de NEXORA, redibujado como vector a partir de la paleta de marca. */
export function Mark({ size = 32, animated = false }: { size?: number; animated?: boolean }) {
  return (
    <svg className={`mark ${animated ? "drawn" : ""}`} viewBox="106 64 851 891" height={size} width={(size * 851) / 891} aria-hidden>
      <path d="M208.5 598V341A162.5 162.5 0 0 1 533.5 341V668A163 163 0 0 0 859.5 668V161" fill="none" stroke="currentColor" strokeWidth="193" strokeLinecap="round" pathLength="1" />
      <circle cx="208" cy="853" r="102" />
    </svg>
  );
}

function Wordmark({ height }: { height: number }) {
  return (
    <svg viewBox="56 74 1258 206" height={height} width={(height * 1258) / 206} aria-hidden>
      <g fill="none" stroke="currentColor" strokeWidth="39">
        <path d="M77 75V278M77 176A80.75 80.75 0 0 1 238.5 176V278" />
        <path d="M318 176H498M478.5 176A80.5 80.5 0 1 0 455 233" />
        <circle cx="828" cy="176" r="80.5" />
        <path d="M990 75V278M990 176A80.5 80.5 0 0 1 1070.5 95.5H1091" />
        <circle cx="1212" cy="176" r="80.5" />
        <path d="M1293 75V278" />
      </g>
      <path fill="currentColor" d="M520 75H566L705 278H658ZM658 75H705L566 278H520Z" />
    </svg>
  );
}

export function Lockup({ size = 40, animated = false }: { size?: number; animated?: boolean }) {
  return (
    <span className="lockup" role="img" aria-label="Nexora" style={{ gap: size * 0.4 }}>
      <Mark size={size} animated={animated} />
      <span style={{ marginBottom: size * 0.09 }}>
        <Wordmark height={size * 0.6} />
      </span>
    </span>
  );
}
