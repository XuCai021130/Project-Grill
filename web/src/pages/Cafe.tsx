import type { ReactNode } from 'react'
import { Chair, Cup, Frames, Lamp, TimeSwitch } from '../lake/Lake'

/** 整屏湖景：窗、吊灯、对面那把等面试官来坐的空椅子，桌上放着 children。登录页和首页共用。 */
export function Cafe({ children, foot }: { children: ReactNode; foot?: ReactNode }) {
  return (
    <div className="cafe" data-lake="area">
      <div className="view">
        <Frames />
        <div className="brand" data-lake="title">
          <h1>面试官请就位</h1>
          <p>面试前，先坐下来把项目过一遍。</p>
        </div>
        <TimeSwitch />
        <Lamp />
        <Chair />
      </div>
      <main className="desk" data-lake="edge">
        <div className="sheets">{children}</div>
        <Cup />
        {foot && <div className="foot">{foot}</div>}
      </main>
    </div>
  )
}
