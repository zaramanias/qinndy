import { categoryStyle } from '../data/categoryStyles'
import { Icon } from './Icon'
export function CategoryBadge({ category }: { category: string }) {
  const style = categoryStyle(category)
  return <span className="category-badge" style={{ color: style.color, background: style.background }}><Icon name={style.icon} /></span>
}
