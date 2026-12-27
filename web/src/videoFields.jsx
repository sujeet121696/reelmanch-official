import Field from './Field'
import { splitList } from './text'
import { Choice } from './ui'

// The video details that Upload, Videos and the Queue's editor ask for.

// YouTube's limits, same as posts/manifest.py: title in characters, description in bytes, tags
// in characters together (commas count, and a tag with a space counts two more for its quotes).
const TITLE_MAX = 100
const DESCRIPTION_MAX = 5000
const TAGS_MAX = 500

// IDs from YouTube's videoCategories.list: the ones a video can be assigned to.
const CATEGORIES = {
  1: 'Film & Animation',
  2: 'Autos & Vehicles',
  10: 'Music',
  15: 'Pets & Animals',
  17: 'Sports',
  19: 'Travel & Events',
  20: 'Gaming',
  22: 'People & Blogs',
  23: 'Comedy',
  24: 'Entertainment',
  25: 'News & Politics',
  26: 'Howto & Style',
  27: 'Education',
  28: 'Science & Technology',
  29: 'Nonprofits & Activism',
}

// Common languages as BCP-47 codes. The browser supplies their names.
const LANGUAGE_CODES =
  'ar bn bg zh-Hans zh-Hant hr cs da nl en et fil fi fr de el gu he hi hu id it ja kn ko lv lt ms ml mr nb fa pl pt pa ro ru sr sk sl es sw sv ta te th tr uk ur vi'
const languageNames = new Intl.DisplayNames(['en'], { type: 'language' })

function byLabel(a, b) {
  return a.label.localeCompare(b.label)
}

const LANGUAGES = LANGUAGE_CODES.split(' ')
  .map((value) => ({ value, label: languageNames.of(value) }))
  .sort(byLabel)

const CATEGORY_OPTIONS = Object.entries(CATEGORIES)
  .map(([value, label]) => ({ value, label }))
  .sort(byLabel)

// Category and language names for a value, or the value itself if it isn't in the lists.
export const categoryName = (id) => CATEGORIES[id] ?? id
export const languageName = (code) => languageNames.of(code)

function tagLength(tags) {
  const list = splitList(tags)
  return list.reduce((sum, t) => sum + [...t].length + (t.includes(' ') ? 2 : 0), Math.max(list.length - 1, 0))
}

function Counter({ used, max }) {
  return <span className={used > max ? 'counter over' : 'counter'}>{`${used} / ${max}`}</span>
}

// A value YouTube returned that isn't in the list is still shown, never replaced by a default.
function Options({ options, value }) {
  const known = !value || options.some((o) => o.value === value)
  return (
    <>
      {!known && <option value={value}>{value}</option>}
      {options.map((o) => (
        <option key={o.value} value={o.value}>
          {o.label}
        </option>
      ))}
    </>
  )
}

export function TitleField({ id, value, onChange, on = 'YouTube' }) {
  return (
    <Field
      label="Title"
      htmlFor={id}
      info={`The video's name on ${on}. Up to ${TITLE_MAX} characters, without < or >.`}
      counter={<Counter used={[...value].length} max={TITLE_MAX} />}
    >
      <input id={id} type="text" value={value} onChange={(e) => onChange(e.target.value)} required />
    </Field>
  )
}

export function DescriptionField({ id, value, onChange, on = 'YouTube' }) {
  const used = new TextEncoder().encode(value).length
  return (
    <Field
      label="Description"
      htmlFor={id}
      info={`The text shown with the video on ${on}. Up to ${DESCRIPTION_MAX} bytes, without < or >. An English letter is 1 byte; emoji and many other letters are 2 to 4.`}
      counter={<Counter used={used} max={DESCRIPTION_MAX} />}
    >
      <textarea id={id} rows="6" value={value} onChange={(e) => onChange(e.target.value)} />
    </Field>
  )
}

// Instagram's limits, same as meta/limits.py.
const CAPTION_MAX = 2200
const HASHTAGS_MAX = 30

// fallback: what is sent when the caption is left empty.
export function CaptionField({ id, value, onChange, fallback }) {
  const text = value.trim() || fallback.trim()
  const used = [...text].length
  const hashtags = text.match(/(?<![\p{L}\p{N}_])#[\p{L}\p{N}_]/gu)?.length ?? 0
  const over = used > CAPTION_MAX || hashtags > HASHTAGS_MAX
  return (
    <Field
      label="Instagram caption"
      htmlFor={id}
      info={`The text under the Reel, up to ${CAPTION_MAX} characters and ${HASHTAGS_MAX} hashtags. If you leave it empty, Instagram gets the description, or the title if there is none.`}
      counter={
        <span className={over ? 'counter over' : 'counter'}>
          {`${used} / ${CAPTION_MAX} · ${hashtags} of ${HASHTAGS_MAX} hashtags`}
        </span>
      }
    >
      <textarea
        id={id}
        rows="4"
        placeholder="Same as the description"
        value={value}
        onChange={(e) => onChange(e.target.value)}
      />
    </Field>
  )
}

// Same as meta/limits.py. An emoji counts as its bytes.
const THREADS_MAX = 500
const threadsLength = (text) =>
  [...text].reduce((sum, c) => sum + (c.codePointAt(0) > 0xffff ? 4 : /\p{So}/u.test(c) ? new Blob([c]).size : 1), 0)

// caption, title: what is sent when this is left empty, the caption only if it fits.
export function ThreadsField({ id, value, onChange, caption, title }) {
  const fallback = threadsLength(caption) <= THREADS_MAX ? caption : title
  const used = threadsLength(value.trim() || fallback.trim())
  return (
    <Field
      label="Threads text"
      htmlFor={id}
      info={`The text of the post, up to ${THREADS_MAX} characters. If you leave it empty, Threads gets the Instagram caption, or the title if the caption is too long.`}
      counter={<Counter used={used} max={THREADS_MAX} />}
    >
      <textarea
        id={id}
        rows="3"
        placeholder={fallback === caption ? 'Same as the Instagram caption' : 'Same as the title'}
        value={value}
        onChange={(e) => onChange(e.target.value)}
      />
    </Field>
  )
}

export function TagsField({ id, value, onChange }) {
  return (
    <Field
      label="Tags"
      htmlFor={id}
      info={`Words or phrases about the video, separated by commas. Up to ${TAGS_MAX} characters together. A tag with a space counts 2 extra.`}
      counter={<Counter used={tagLength(value)} max={TAGS_MAX} />}
    >
      <input
        id={id}
        type="text"
        placeholder="cooking, easy dinner"
        value={value}
        onChange={(e) => onChange(e.target.value)}
      />
    </Field>
  )
}

// emptyLabel: offers an empty choice with this text, for when the category may stay as it is.
export function CategoryField({ id, value, onChange, emptyLabel }) {
  return (
    <Field label="Category" htmlFor={id} info="The YouTube category the video is filed under.">
      <select id={id} value={value} onChange={(e) => onChange(e.target.value)}>
        {emptyLabel && <option value="">{emptyLabel}</option>}
        <Options options={CATEGORY_OPTIONS} value={value} />
      </select>
    </Field>
  )
}

export function LanguageField({ id, label, info, value, onChange }) {
  return (
    <Field label={label} htmlFor={id} info={info}>
      <select id={id} value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">Not set</option>
        <Options options={LANGUAGES} value={value} />
      </select>
    </Field>
  )
}

export function PaidPromotionField({ checked, onChange }) {
  return (
    <Choice
      label="Paid promotion"
      info="Tick it if the video includes a sponsorship or product placement."
      checked={checked}
      onChange={onChange}
    />
  )
}
