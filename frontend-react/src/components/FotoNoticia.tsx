type Props = {
  src: string;
  x?: number | null;
  y?: number | null;
  className?: string;
  alt?: string;
};

export default function FotoNoticia({ src, x, y, className = "", alt = "" }: Props) {
  const recortar = x != null || y != null;
  return (
    <>
      {!recortar && (
        // eslint-disable-next-line @next/next/no-img-element -- fondo para fotos sin recorte
        <img aria-hidden src={src} alt="" className="absolute inset-0 h-full w-full scale-110 object-cover opacity-50 blur-xl saturate-150" />
      )}
      {/* eslint-disable-next-line @next/next/no-img-element -- archivo de la API o vista previa local */}
      <img src={src} alt={alt} className={`relative h-full w-full ${recortar ? "object-cover" : "object-contain"} ${className}`}
        style={{ objectPosition: `${x ?? 50}% ${y ?? 50}%` }} />
    </>
  );
}
