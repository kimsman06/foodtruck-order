import { useCart } from '../../cart'

/** 장바구니 내용은 두고 멱등 키만 새로 만든다. 취소·실패 뒤 다시 주문할 때 쓴다. */
export function useRenewCartKey(): () => void {
  return useCart().renewKey
}
