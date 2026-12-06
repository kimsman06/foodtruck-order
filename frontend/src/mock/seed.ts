import type { Menu, Truck } from '../types'

export const SEED_TRUCKS: Truck[] = [
  { truckId: 'truck-01', name: '불꽃 닭꼬치', location: '대운동장 정문 앞', waitMinutes: 8, open: true },
  { truckId: 'truck-02', name: '달콤 크레페', location: '학생회관 광장', waitMinutes: 5, open: true },
  { truckId: 'truck-03', name: '한입 타코', location: '본관 잔디밭', waitMinutes: 12, open: true },
  { truckId: 'truck-04', name: '심야 떡볶이', location: '공학관 뒤편', waitMinutes: 0, open: false },
]

export const SEED_MENUS: Record<string, Menu[]> = {
  'truck-01': [
    { menuId: 'm-0101', name: '소금 닭꼬치', price: 4000, stock: 30, soldOut: false },
    { menuId: 'm-0102', name: '양념 닭꼬치', price: 4500, stock: 25, soldOut: false },
    { menuId: 'm-0103', name: '치즈 닭꼬치', price: 5500, stock: 2, soldOut: false },
    { menuId: 'm-0104', name: '레몬 에이드', price: 3000, stock: 0, soldOut: true },
  ],
  'truck-02': [
    { menuId: 'm-0201', name: '바나나 누텔라 크레페', price: 6000, stock: 20, soldOut: false },
    { menuId: 'm-0202', name: '딸기 생크림 크레페', price: 6500, stock: 15, soldOut: false },
    { menuId: 'm-0203', name: '햄치즈 크레페', price: 5500, stock: 10, soldOut: false },
  ],
  'truck-03': [
    { menuId: 'm-0301', name: '불고기 타코', price: 5000, stock: 18, soldOut: false },
    { menuId: 'm-0302', name: '새우 타코', price: 6000, stock: 12, soldOut: false },
    { menuId: 'm-0303', name: '나초 칩', price: 3500, stock: 40, soldOut: false },
  ],
  'truck-04': [
    { menuId: 'm-0401', name: '국물 떡볶이', price: 5000, stock: 0, soldOut: true },
    { menuId: 'm-0402', name: '순대', price: 4000, stock: 0, soldOut: true },
  ],
}
