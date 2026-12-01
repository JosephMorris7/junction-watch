export default function Logo({ large = false }: { large?: boolean }) {
  return (
    <span className="flex items-center gap-3">
      <span aria-hidden className={`flex flex-col items-center gap-[3px] rounded-full bg-[#03060b] ring-1 ring-white/20 ${large ? 'p-[7px]' : 'p-[5px]'}`}>
        {['stop', 'amber', 'go'].map(c => <span key={c} className={`rounded-full ${large ? 'size-[9px]' : 'size-[7px]'}`} style={{ background: `var(--${c}-lamp)`, boxShadow: `0 0 8px var(--${c}-lamp)` }} />)}
      </span>
      <span className={`word whitespace-nowrap font-bold tracking-tight ${large ? 'text-2xl' : 'text-[17px]'}`}>Junction Watch</span>
    </span>
  )
}
