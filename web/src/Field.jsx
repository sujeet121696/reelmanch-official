import { cloneElement } from 'react'
import Info from './Info'

// One input, select or textarea (`children`) with its label on the top border of its box.
// Only a legend can leave a gap in a border on any background, so the box is a fieldset. To a
// screen reader it is no group: the label names the control as usual.
// info: what the field is for and what it accepts, behind the icon.
// hint: a warning that has to be seen, so it is always visible.
// counter: how much of a limit is used, under the box. after: goes under the box too.
export default function Field({ label, htmlFor, info, hint, counter, after, children }) {
  return (
    <div className="field">
      <fieldset className="field-box" role="none">
        <legend>
          <label htmlFor={htmlFor}>{label}</label>
        </legend>
        {cloneElement(children, { 'aria-describedby': `${htmlFor}-info` })}
        <Info id={`${htmlFor}-info`} label={label}>
          {info}
        </Info>
      </fieldset>
      {counter}
      {hint && <p className="hint">{hint}</p>}
      {after}
    </div>
  )
}
