import Field from '../Field'
import Info from '../Info'
import { platformList } from '../platforms'

// Same as meta/limits.py.
const INSTAGRAM_MAX = 3
export const FACEBOOK_MAX = 10

// Who the user picked: their own channels (by key), and what they typed for other accounts.
export const NOBODY = { channels: [], instagram: '', facebook: '' }

const typed = (text) => text.split(/[\s,]+/).map((t) => t.replace(/^@/, '')).filter(Boolean)
const unique = (list) => [...new Set(list)]

// The accounts of another of the user's channels that can be invited. None that `channel` has too.
function accountsOf(other, channel, platforms) {
  const { meta } = other
  const own = channel.meta
  return {
    instagram:
      platforms.includes('instagram') && meta?.instagram_name && meta.instagram_name !== own?.instagram_name
        ? meta.instagram_name
        : null,
    facebook: platforms.includes('facebook') && meta && meta.page_id !== own?.page_id ? meta.page_id : null,
  }
}

// Who is really invited: { instagram: [username], facebook: [Page ID], names, problem }.
export function invitations({ channel, others, also, platforms, wanted }) {
  const picked = others
    .filter((c) => wanted.channels.includes(c.key) && !also.includes(c))
    .map((c) => ({ ...accountsOf(c, channel, platforms), pageName: c.meta?.page_name }))
  const pageNames = Object.fromEntries(picked.filter((a) => a.facebook).map((a) => [a.facebook, a.pageName]))
  const instagram = platforms.includes('instagram')
    ? unique([...picked.map((a) => a.instagram).filter(Boolean), ...typed(wanted.instagram)])
    : []
  const facebook = platforms.includes('facebook')
    ? unique([...Object.keys(pageNames), ...typed(wanted.facebook)])
    : []
  let problem = null
  if (instagram.length > INSTAGRAM_MAX) {
    problem = `Instagram allows ${INSTAGRAM_MAX} collaborators, and you picked ${instagram.length}.`
  } else if (facebook.length > FACEBOOK_MAX) {
    problem = `Facebook allows ${FACEBOOK_MAX} invitations a day, and you picked ${facebook.length}.`
  } else if (facebook.some((id) => !/^\d+$/.test(id))) {
    problem = 'A Facebook collaborator has to be a Page ID, which is a number.'
  }
  const names = [...instagram.map((n) => `@${n}`), ...facebook.map((id) => pageNames[id] ?? `Page ${id}`)]
  return { instagram, facebook, names, problem }
}

// about: says which video this is for, if there are several.
export default function Collaborators({ about, channel, others, also, platforms, wanted, onChange }) {
  const set = (change) => onChange({ ...wanted, ...change })
  const mine = others
    .map((c) => ({ other: c, ...accountsOf(c, channel, platforms) }))
    .filter((a) => a.instagram || a.facebook)
  return (
    <section className="panel">
      <div className="with-info">
        <h2>Collaborators (optional)</h2>
        <Info label="collaborators">
          They get an invitation to share this one post. It shows on their account too once they accept. Without a pick
          here, nobody is invited.
        </Info>
      </div>
      {about}
      {mine.length > 0 && (
        <fieldset className="tiles" aria-label="Invite your channels">
          {mine.map(({ other, instagram, facebook }) => {
            const ownPost = also.includes(other)
            const on = [instagram && 'instagram', facebook && 'facebook'].filter(Boolean)
            return (
              <label className="tile" key={other.key}>
                <input
                  type="checkbox"
                  disabled={ownPost}
                  checked={!ownPost && wanted.channels.includes(other.key)}
                  onChange={(e) =>
                    set({
                      channels: e.target.checked
                        ? [...wanted.channels, other.key]
                        : wanted.channels.filter((k) => k !== other.key),
                    })
                  }
                />
                <span>
                  <strong>{other.display_name}</strong>
                  <small>{ownPost ? 'Gets a post of its own already' : `Invite on ${platformList(on)}`}</small>
                </span>
              </label>
            )
          })}
        </fieldset>
      )}
      {platforms.includes('instagram') && (
        <Field
          label={mine.length > 0 ? 'Other Instagram accounts' : 'Instagram accounts'}
          htmlFor="instagram-collaborators"
          info={`Usernames, separated by commas. Up to ${INSTAGRAM_MAX} collaborators in all. A wrong name can make Instagram refuse the post.`}
        >
          <input
            id="instagram-collaborators"
            type="text"
            placeholder="@username"
            value={wanted.instagram}
            onChange={(e) => set({ instagram: e.target.value })}
          />
        </Field>
      )}
      {platforms.includes('facebook') && (
        <Field
          label={mine.length > 0 ? 'Other Facebook Pages' : 'Facebook Pages'}
          htmlFor="facebook-collaborators"
          info={`Page IDs, which are numbers, separated by commas. Only Pages, not profiles. Up to ${FACEBOOK_MAX} invitations in 24 hours.`}
        >
          <input
            id="facebook-collaborators"
            type="text"
            placeholder="Page ID"
            value={wanted.facebook}
            onChange={(e) => set({ facebook: e.target.value })}
          />
        </Field>
      )}
    </section>
  )
}
