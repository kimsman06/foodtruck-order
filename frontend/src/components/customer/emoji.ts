// 메뉴·트럭 이름에 어울리는 이모지(사진이 없을 때 자리 표시)
const EMOJI_RULES: [RegExp, string][] = [
  [/닭|꼬치|치킨/, '🍢'],
  [/크레페|와플|팬케이크/, '🥞'],
  [/타코|부리토/, '🌮'],
  [/나초|칩|감자|튀김/, '🍟'],
  [/떡볶이|매운/, '🌶️'],
  [/순대|소시지|핫도그/, '🌭'],
  [/버거/, '🍔'],
  [/피자/, '🍕'],
  [/빙수|아이스|젤라또/, '🍧'],
  [/커피|라떼/, '☕'],
  [/에이드|음료|주스|콜라|사이다|티/, '🥤'],
]
const FALLBACK = ['🍽️', '🍱', '🥟', '🍜', '🍙', '🧆']

export function menuEmoji(name: string): string {
  for (const [re, e] of EMOJI_RULES) if (re.test(name)) return e
  const h = Array.from(name).reduce((s, c) => s + c.charCodeAt(0), 0)
  return FALLBACK[h % FALLBACK.length]
}
