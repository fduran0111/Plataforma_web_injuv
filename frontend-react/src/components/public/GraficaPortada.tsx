export type SeccionIlustrada = "oportunidades" | "organizaciones" | "noticias" | "biblioteca";

/** Grabados de las secciones públicas. */
export default function GraficaPortada({ seccion }: { seccion: SeccionIlustrada }) {
  return (
    <svg viewBox="0 0 320 210" fill="none" aria-hidden="true" focusable="false" className="block h-full w-full">
      {seccion === "biblioteca" && <g transform="rotate(-6 160 105)" strokeLinejoin="round">
        <path d="M42 49q61-16 115 13 54-29 121-14v121q-66-14-121 10-53-24-115-11Z" fill="#684326"/>
        <path d="M49 40q61-14 108 19 53-32 112-18v116q-60-13-112 17-49-30-108-17Z" fill="#ffefcf"/>
        <path d="M157 59q53-32 112-18v116q-60-13-112 17Z" fill="#ffe2a6"/>
        <g stroke="#9d6630" strokeWidth="2.5" strokeLinecap="round">
          <path d="M157 62v106M67 68q40-4 72 14M67 81q40-4 72 14M67 94q40-4 62 9M67 120q40-4 72 14M67 133q28-3 48 4"/>
          <path d="M177 81q16-9 32-11M177 95q16-9 32-11M177 121q36-20 72-16M177 134q29-16 53-16"/>
        </g>
        <path d="M217 39q9-2 18-2v56l-9-7-9 10Z" fill="#934932"/>
      </g>}
      {seccion === "oportunidades" && <>
        <g stroke="#83c8ff" strokeWidth="1.5" opacity=".75">
          {[0, 1, 2, 3, 4, 5].map(i => <path key={i} transform={`translate(${i * 7} ${i * 9})`} d="M-40 126C8 28 64 25 104 50s46 46 80-2 70-51 130-38" />)}
        </g>
        <path d="M38 173c41-4 31-41 72-43l48-2c48-2 14-46 66-50" stroke="#fff3dd" strokeWidth="4" strokeDasharray="6 5" />
        <circle cx="38" cy="173" r="7" fill="#0052cc" stroke="#fff3dd" strokeWidth="4"/>
        <path d="M228 81s-23-27-23-41a23 23 0 0 1 46 0c0 14-23 41-23 41Z" fill="#c5eeff"/>
        <circle cx="228" cy="40" r="8" fill="#164ba8"/>
      </>}
      {seccion === "organizaciones" && <>
        <g stroke="#8fd9bc" strokeWidth="2" strokeDasharray="4 5">
          <path d="m42 134 78-87 96 19 54 85-131 23-97-40 174-68M120 47l19 127" />
        </g>
        <g fill="#90d9b7" stroke="#11544b" strokeWidth="4" strokeLinejoin="round">
          <path d="m16 123 26-22 26 22v32H16Z M98 41l22-19 22 19v25H98Z M248 145l22-18 22 18v26h-44Z" />
          <path d="M107 166l33-28 33 28v31h-66Z" fill="#e0f4ce"/>
        </g>
        <path d="M176 54 216 22l40 32v39h-80Z" fill="#e0f4ce"/>
        <g fill="#11544b"><path d="M209 93V66h14v27ZM33 155v-19h14v19ZM134 197v-22h12v22Z"/><circle cx="216" cy="52" r="6"/></g>
      </>}
      {seccion === "noticias" && <g transform="rotate(-9 163 106)">
        <path d="M91 41h167v151H91Z" fill="#6e2131" stroke="#f49991" strokeWidth="2"/>
        <path d="M71 23h170v154H71Z" fill="#ffe6ce"/>
        <path d="M86 41h138v8H86Z" fill="#942b3c"/>
        <path d="M86 58h138" stroke="#942b3c" strokeWidth="2"/>
        <path d="M86 72h66v67H86Z" fill="#efa19a"/>
        <path d="m86 131 22-28 16 13 14-24 14 18v29H86Z" fill="#a03545"/>
        <circle cx="103" cy="88" r="7" fill="#ffe6ce"/>
        <g stroke="#942b3c" strokeWidth="4"><path d="M164 75h59m-59 11h53m-53 11h56m-56 18h58m-58 11h51m-51 11h58M86 151h131"/></g>
      </g>}
    </svg>
  );
}
