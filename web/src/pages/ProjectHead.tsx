import { NavLink } from 'react-router-dom'

/** 项目名和项目里的几个页面。 */
export const ProjectHead = ({ id, name }: { id: number; name: string }) => (
  <header>
    <h1>{name}</h1>
    <nav className="tabs" aria-label="这个项目的页面">
      <NavLink to={`/p/${id}`} end>复习报告</NavLink>
      <NavLink to={`/p/${id}/material`}>材料</NavLink>
    </nav>
  </header>
)
