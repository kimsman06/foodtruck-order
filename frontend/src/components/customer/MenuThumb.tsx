// 메뉴 사진. 사진이 없거나 불러오지 못하면 이름에 맞는 이모지로 대신한다.
import { useState } from 'react'
import { menuEmoji } from './emoji'

const SIZE = {
  sm: 'h-12 w-12 text-2xl',
  md: 'h-20 w-20 text-4xl',
  lg: 'h-16 w-16 text-4xl',
}

export default function MenuThumb({
  name,
  imageUrl,
  size = 'md',
  dim,
}: {
  name: string
  imageUrl?: string | null
  size?: keyof typeof SIZE
  dim?: boolean
}) {
  const [broken, setBroken] = useState(false)
  const cls = `${SIZE[size]} shrink-0 overflow-hidden rounded-xl ${dim ? 'opacity-40 grayscale' : ''}`
  if (imageUrl && !broken) {
    return <img src={imageUrl} alt="" loading="lazy" onError={() => setBroken(true)} className={`${cls} object-cover`} />
  }
  return (
    <div aria-hidden className={`${cls} flex items-center justify-center bg-gradient-to-br from-brand-100 to-amber-50`}>
      {menuEmoji(name)}
    </div>
  )
}
