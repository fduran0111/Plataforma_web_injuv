import { ExternalLink } from "lucide-react";

export function enlaceSocial(valor: string) {
  const texto = valor.trim();
  if (!/^(?:https?:\/\/|(?:[\w-]+\.)+[a-z]{2,}(?:[/?#]|$))/i.test(texto)) return null;
  try {
    const url = new URL(/^https?:\/\//i.test(texto) ? texto : `https://${texto}`);
    if (url.username || url.password || !url.hostname.includes(".")) return null;
    const host = url.hostname.replace(/^www\./, "");
    const nombre = /(^|\.)instagram\.com$/.test(host) ? "Instagram"
      : /(^|\.)(facebook\.com|fb\.com|fb\.me)$/.test(host) ? "Facebook"
      : /(^|\.)(x|twitter)\.com$/.test(host) ? "X" : host;
    return { href: url.href, nombre };
  } catch {
    return null;
  }
}

function IconoRed({ nombre }: { nombre: string }) {
  const props = { viewBox: "0 0 24 24", className: "size-5 shrink-0", "aria-hidden": true } as const;
  if (nombre === "Instagram") return (
    <svg {...props} fill="none" stroke="currentColor" strokeWidth="2">
      <rect x="3" y="3" width="18" height="18" rx="5" /><circle cx="12" cy="12" r="4.3" />
      <circle cx="17.5" cy="6.6" r="1.2" fill="currentColor" stroke="none" />
    </svg>
  );
  if (nombre === "Facebook") return (
    <svg {...props} fill="currentColor"><path d="M14 22v-9h3l.5-3.5H14V7.3c0-1 .3-1.8 1.8-1.8h1.9V2.3c-.7-.1-1.6-.2-2.8-.2-2.9 0-4.9 1.8-4.9 5.1v2.3H7V13h3v9z" /></svg>
  );
  if (nombre === "X") return (
    <svg {...props} fill="currentColor"><path d="M18.9 2H22l-6.8 7.8L23.2 22h-6.3l-4.95-7.49L5.4 22H2.2l8.33-9.52L2.85 2h6.47l4.55 6.84L18.9 2ZM17.98 20h1.75L8.37 3.88H6.5L17.98 20Z" /></svg>
  );
  return <ExternalLink {...props} />;
}

export default function RedesSociales({ urls }: { urls: string[] }) {
  const redes = [...new Set(urls)].map(enlaceSocial).filter(r => r !== null);
  if (!redes.length) return null;
  return (
    <nav aria-label="Redes sociales" className="border-t-[1.5px] border-dashed border-tinta/25 pt-4">
      <p className="mb-2 font-semibold text-fg">Redes sociales</p>
      <div className="flex flex-wrap gap-2">
        {redes.map(({ href, nombre }, i) => (
          <a key={`${href}-${i}`} href={href} target="_blank" rel="noopener noreferrer"
            className="inline-flex min-h-11 max-w-full items-center gap-2 rounded-full border border-border px-3 font-semibold text-fg-secondary transition-colors hover:border-brand hover:text-brand focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand">
            <IconoRed nombre={nombre} /><span className="truncate">{nombre}</span>
            <span className="sr-only"> (abre en una pestaña nueva)</span>
          </a>
        ))}
      </div>
    </nav>
  );
}
