import { FileText, Palette, Zap } from 'lucide-react'

const ICONS = { automation: Zap, script: FileText, scene: Palette }

export default function KindIcon({ kind, size }) {
  const Icon = ICONS[kind] || Zap
  return <Icon size={size} />
}
