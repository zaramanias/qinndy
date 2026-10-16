import type { IconName } from '../components/Icon'

interface CategoryStyle { icon: IconName; color: string; background: string }
export const categoryStyles: Record<string, CategoryStyle> = {
  groceries: { icon: 'groceries', color: '#63A86B', background: '#E8F4E9' },
  restaurants: { icon: 'restaurants', color: '#E58A4A', background: '#FCEEDF' },
  beauty: { icon: 'beauty', color: '#D67CA5', background: '#F9E8F0' },
  sports: { icon: 'sports', color: '#4FA8A8', background: '#E3F3F3' },
  books: { icon: 'books', color: '#8D73B8', background: '#EEE9F6' },
  home: { icon: 'furniture', color: '#B78A5A', background: '#F4ECE4' },
  clothing: { icon: 'clothing', color: '#C06E8C', background: '#F7E7ED' },
  transport: { icon: 'transport', color: '#527FA8', background: '#E5EEF6' },
  housing: { icon: 'home', color: '#7A8D68', background: '#EBF0E7' },
  subscriptions: { icon: 'subscriptions', color: '#6876B8', background: '#E9EBF7' },
  travel: { icon: 'travel', color: '#4294B8', background: '#E3F1F7' },
  education: { icon: 'education', color: '#9B78C2', background: '#F0EAF7' },
  school: { icon: 'school', color: '#D4A03C', background: '#F9F0DA' },
  child: { icon: 'child', color: '#E39A72', background: '#FAECE4' },
  gifts: { icon: 'gifts', color: '#D96875', background: '#F9E5E7' },
  work: { icon: 'work', color: '#657A8B', background: '#E9EEF1' },
  health: { icon: 'health', color: '#D85C61', background: '#F9E3E4' },
  pets: { icon: 'pets', color: '#A67950', background: '#F2EAE3' },
  electronics: { icon: 'electronics', color: '#4E73A8', background: '#E6ECF5' },
  other: { icon: 'other', color: '#8A8F94', background: '#ECEEEF' },
}
export const categoryStyle = (id: string): CategoryStyle => categoryStyles[id] ?? categoryStyles.other
