// Grey shapes in the place of what is still being read. Each skeleton uses the markup and classes of
// the real thing, so nothing moves when that arrives: change a list or panel, change its skeleton too.
// Only for reading data whose shape is known. A button that is working says so itself ("Saving…").

// One grey shape. Inside real text elements it is as high as the text, so the line keeps its height.
// width and height: any CSS size. className: `box` for anything that isn't text.
function Bone({ width, height, className = '' }) {
  return <span className={`bone ${className}`} style={{ width, height }} />
}

// label: what is being read, for screen readers. They skip the shapes.
function Loading({ label, children }) {
  return (
    <div className="skeleton">
      <p className="unseen" role="status">
        {label}
      </p>
      <div aria-hidden="true">
        {children}
      </div>
    </div>
  )
}

// Different lengths look like text; the same ones in every row look like a table.
const LENGTHS = ['62%', '46%', '74%', '54%', '68%']
const rows = (n) => LENGTHS.slice(0, n)

const Button = ({ width = 38 }) => <Bone className="box" width={width} height={38} />

// counter: it shows how much of a limit is used, under the box.
function FieldBone({ className = 'field-bone', counter }) {
  return (
    <div className="field">
      <Bone className={`box ${className}`} />
      {counter && (
        <span className="counter">
          <Bone width={48} />
        </span>
      )}
    </div>
  )
}

function FiltersBone() {
  return (
    <div className="filters">
      <FieldBone />
      <FieldBone />
      <FieldBone />
    </div>
  )
}

// Until the channels are known: the title, and the screen's own skeleton under it.
// buttons: how wide the ones next to the title are.
export function ScreenSkeleton({ title, buttons, children }) {
  return (
    <>
      <header className="page-header">
        <h1>{title}</h1>
        <div className="page-actions" aria-hidden="true">
          {buttons.map((width, i) => (
            <Bone key={i} className="box" width={width} height={38} />
          ))}
        </div>
      </header>
      {children}
    </>
  )
}

export function QueueSkeleton() {
  return (
    <Loading label="Loading the queue…">
      <p className="hint lead-hint">
        <Bone width={280} />
      </p>
      <FiltersBone />
      <section className="queue-group">
        <h2>
          <span>
            <Bone width={110} />
          </span>
        </h2>
        <ul className="rows panel">
          {rows(5).map((length) => (
            <li key={length} className="queue-item">
              <div className="queue-row">
                <div className="when">
                  <strong>
                    <Bone width={52} />
                  </strong>
                  <span>
                    <Bone width={76} />
                  </span>
                </div>
                <div className="row-main">
                  <strong>
                    <Bone width={length} />
                  </strong>
                  <span>
                    <Bone width="34%" />
                  </span>
                </div>
                <ul className="platforms">
                  <li className="on-platform">
                    <span>
                      <Bone width={58} />
                    </span>
                    <Bone className="box pill-bone" width={92} />
                    <div className="on-note" />
                    <div className="on-actions">
                      <Button />
                      <Button />
                    </div>
                  </li>
                </ul>
              </div>
            </li>
          ))}
        </ul>
      </section>
    </Loading>
  )
}

export function VideosSkeleton() {
  return (
    <Loading label="Loading the channel's videos…">
      <FiltersBone />
      <section className="panel bulk">
        <div className="bulk-bar">
          <span>
            <Bone width={96} />
          </span>
          <div className="button-row">
            {[100, 84, 138, 96].map((width) => (
              <Bone key={width} className="box" width={width} height={30} />
            ))}
          </div>
        </div>
      </section>
      <ul className="rows panel">
        {[...rows(5), '58%', '42%'].map((length) => (
          <li key={length} className="queue-item">
            <div className="queue-row video-row">
              <Bone className="box tick" />
              <Bone className="box picture" />
              <div className="row-main">
                <strong>
                  <Bone width={length} />
                </strong>
                <span>
                  <Bone width="30%" />
                </span>
              </div>
              <div className="row-actions">
                <Bone className="box pill-bone" width={72} />
                <Button />
                <Button />
              </div>
            </div>
          </li>
        ))}
      </ul>
    </Loading>
  )
}

// The channel's videos with unanswered comments, next to them
export function ScanSkeleton() {
  return (
    <Loading label="Scanning the channel…">
      <h2>
        <Bone width="80%" />
      </h2>
      <div className="scan-results">
        {rows(5).map((length) => (
          <p key={length}>
            <Bone width={length} />
          </p>
        ))}
      </div>
    </Loading>
  )
}

export function CommentsSkeleton() {
  return (
    <Loading label="Loading comments…">
      <h2>
        <Bone width={90} />
      </h2>
      <ul className="comments">
        {rows(3).map((length) => (
          <li key={length} className="panel comment">
            <p className="comment-author">
              <Bone width={120} />
            </p>
            <p className="comment-text">
              <Bone width={length} />
            </p>
            <Bone className="box reply-bone" />
            <div className="button-row">
              <Button width={104} />
              <Button width={140} />
              <Button />
            </div>
          </li>
        ))}
      </ul>
    </Loading>
  )
}

function StatBones({ amount, className = '' }) {
  return (
    <div className={`stats ${className}`}>
      {rows(amount).map((length) => (
        <div key={length} className="stat panel">
          <p className="stat-label">
            <Bone width={length} />
          </p>
          <p className="stat-value">
            <Bone width="40%" />
          </p>
        </div>
      ))}
    </div>
  )
}

export function StatsSkeleton() {
  return (
    <Loading label="Asking YouTube…">
      <h2 className="dates-bone">
        <Bone width={210} />
      </h2>
      <StatBones amount={3} className="lead" />
      <StatBones amount={4} />
    </Loading>
  )
}

export function ChannelsSkeleton() {
  return (
    <Loading label="Loading your channels…">
      <ul className="rows panel">
        {rows(3).map((length) => (
          <li key={length} className="queue-item">
            <div className="channel-row">
              <Bone className="box avatar" />
              <div className="row-main">
                <strong>
                  <Bone width="24%" />
                </strong>
                <p className="hint">
                  <Bone width={length} />
                </p>
              </div>
              <Bone className="box pill-bone" width={84} />
              <Button />
            </div>
          </li>
        ))}
      </ul>
    </Loading>
  )
}

// Upload and Comments show their form as soon as the channel is known.
export function UploadSkeleton() {
  return (
    <Loading label="Loading your channels…">
      <div className="split upload-layout">
        <div className="split-main sections">
          {[96, 140, 180].map((height) => (
            <div key={height} className="panel">
              <h2>
                <Bone width={160} />
              </h2>
              <Bone className="box" height={height} />
            </div>
          ))}
        </div>
        <div className="split-side summary">
          <div className="panel">
            <Bone className="box stage-bone" />
            <p>
              <Bone width="70%" />
            </p>
            <p>
              <Bone width="50%" />
            </p>
            <Button width="100%" />
          </div>
        </div>
      </div>
    </Loading>
  )
}

export function CommentsStartSkeleton() {
  return (
    <Loading label="Loading your channels…">
      <div className="split comments-layout">
        <div className="split-side">
          <div className="panel">
            <div className="one-video">
              <FieldBone />
              <Button width={210} />
            </div>
          </div>
        </div>
        <div className="split-main">
          <div className="empty">
            <Bone className="box icon" />
            <h2>
              <Bone width={220} />
            </h2>
            <p>
              <Bone width={300} />
            </p>
          </div>
        </div>
      </div>
    </Loading>
  )
}

// The form that changes one uploaded video, inside its row
export function EditorSkeleton() {
  return (
    <Loading label="Loading current details from YouTube…">
      <div className="row-editor">
        <FieldBone counter />
        <FieldBone className="description-bone" counter />
        <div className="field-pair">
          <FieldBone counter />
          <FieldBone />
        </div>
        <div className="field-pair">
          <FieldBone />
          <FieldBone />
        </div>
        <FieldBone />
        <Bone className="box" width="50%" height={66} />
        <Bone className="box" width="30%" height={28} />
        <Button width={124} />
      </div>
    </Loading>
  )
}

// Things to tick, with the line that ticks them all
export function ChoicesSkeleton({ label }) {
  return (
    <Loading label={label}>
      <p className="choices-label">
        <Bone width={160} />
      </p>
      <div className="choices-bones">
        <div className="choice">
          <Bone className="box tick" />
          <Bone width={40} />
        </div>
        {rows(3).map((length) => (
          <div key={length} className="choice">
            <Bone className="box tick" />
            <div className="choice-bone">
              <Bone width={length} />
              <small>
                <Bone width="24%" />
              </small>
            </div>
          </div>
        ))}
      </div>
    </Loading>
  )
}

export function FramesSkeleton({ amount }) {
  return (
    <Loading label="Reading frames…">
      <p className="frames-label">
        <Bone width={150} />
      </p>
      <div className="frames">
        {Array.from({ length: amount }, (_, i) => (
          <div key={i} className="frame-bone">
            <Bone className="box picture" />
            <Bone width={36} />
          </div>
        ))}
      </div>
    </Loading>
  )
}

// A line of text
export function LineSkeleton({ label, width }) {
  return (
    <Loading label={label}>
      <p>
        <Bone width={width} />
      </p>
    </Loading>
  )
}
