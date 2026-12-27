import { APP_NAME } from '../brand'
import { usePath } from '../router'
import { PageHeader } from '../ui'

const POST_YAML = `video: my-short.mp4
title: "Will it fit? #Shorts"
description: What the video shows
tags: [travel, cabin bag]
ai_label: false
platforms: [youtube, facebook, instagram, threads]`

// Only what the app does today. When a feature changes, change its topic in the same commit
// (docs/DESIGN.md, "Help"). `screen` is the screen a topic is about, if there is one. The first
// topic is the one /help opens.
const TOPICS = [
  {
    id: 'start',
    title: 'Getting started',
    screen: 'admin',
    about: 'Connect a YouTube channel once. After that, everything else works from these screens. For Facebook, Instagram and Threads, see the next topic.',
    body: (
      <>
        <ol>
          <li>
            In the <a href="https://console.cloud.google.com/">Google Cloud Console</a>, create a project and enable{' '}
            <strong>YouTube Data API v3</strong> and <strong>YouTube Analytics API</strong>.
          </li>
          <li>
            There, create an OAuth client ID of the type <strong>Desktop app</strong> and download its JSON file. One
            works for all your channels.
          </li>
          <li>
            Add your channel in <a href="/admin">Admin</a>. A name is enough.
          </li>
          <li>Save the JSON file at the path Admin shows, then reload the page.</li>
          <li>
            Press <strong>Sign in with Google</strong> and pick the account and channel. Google's page opens in your
            browser.
          </li>
          <li>
            Admin shows which YouTube channel you got. If it's right, press{' '}
            <strong>Yes, always use this channel</strong>, and the app refuses a sign-in for any other.
          </li>
        </ol>
        <p>
          Click anywhere on a row to open or close it. If you typed something in it, only the close button closes it, so
          nothing is lost by accident. On every screen, point at an icon to see its name. The <strong>i</strong> in a circle explains what is next to
          it: point at it, or tap it.
        </p>
        <p className="hint">
          While the Google project's consent screen is in "Testing", sign-ins expire after 7 days. Publish it to
          production to stop that.
        </p>
      </>
    ),
  },
  {
    id: 'meta',
    title: 'Facebook, Instagram and Threads',
    screen: 'admin',
    about: 'Connect a Facebook Page and its Instagram account once for each channel. Then you can post Reels there, and on Threads.',
    body: (
      <>
        <h3>What you need</h3>
        <ul>
          <li>A Facebook Page you may post on. Posting to a personal profile is not possible.</li>
          <li>For Instagram, a Business or Creator account that is linked to that Page.</li>
        </ul>
        <h3>Make your Meta app, once</h3>
        <ol>
          <li>
            Open <a href="https://developers.facebook.com/apps/creation/">developers.facebook.com</a> and create an app.
          </li>
          <li>
            Add the use cases <strong>Manage everything on your Page</strong> and{' '}
            <strong>Manage messaging &amp; content on Instagram</strong>. For Instagram, choose the setup with Facebook
            Login. For Threads, also add <strong>Access the Threads API</strong>. If Meta doesn't let you combine them,
            make a second app for Threads. Meta changes these names now and then.
          </li>
          <li>
            Under App settings, Basic, copy the App ID and the App secret.
          </li>
        </ol>
        <h3>Connect a channel</h3>
        <ol>
          <li>
            In <a href="/admin">Admin</a>, press <strong>Edit</strong> on the channel, then <strong>Connect</strong>.
            Save the App ID and secret.
          </li>
          <li>
            In the <a href="https://developers.facebook.com/tools/explorer">Graph API Explorer</a>, pick your app, add the
            permissions Admin lists and press <strong>Generate Access Token</strong>. Choose your Page and Instagram
            account when Facebook asks.
          </li>
          <li>
            If the Page is in a business portfolio (Meta Business Suite), also add <code>business_management</code>,{' '}
            <code>ads_management</code> and <code>ads_read</code>. This app never uses them for ads.
          </li>
          <li>
            Paste the token, press <strong>Find my accounts</strong>, pick the Page of this channel and connect. Nothing is posted.
            Each channel posts only to its own accounts, and Admin warns if two channels have the same Page.
          </li>
        </ol>
        <ul>
          <li>Admin shows the date to reconnect by, if Meta gives one. Press Reconnect and use a new token.</li>
          <li>
            Publish the Meta app before you post for real. Until then,{' '}
            <a href="https://developers.facebook.com/documentation/development/build-and-test/app-modes">only people with a role on
            the app</a> can see its posts. Test with one video, and open the post while signed out.
          </li>
        </ul>
        <h3>Threads</h3>
        <ol>
          <li>Connect Instagram first. Threads takes no video files, so it gets each video from your Instagram post.</li>
          <li>
            In your Meta app, open App roles, Roles, press <strong>Add People</strong> and add your Threads account as a{' '}
            <strong>Threads Tester</strong>. Then accept the invitation in Threads: Settings, Account, Website
            permissions.
          </li>
          <li>
            In the settings of the Threads use case, add <code>threads_basic</code> and{' '}
            <code>threads_content_publish</code>, copy the <strong>Threads app secret</strong>, and make an access token
            for your account.
          </li>
          <li>
            In <a href="/admin">Admin</a>, press <strong>Edit</strong>, then <strong>Connect</strong> under Threads, and
            paste both.
          </li>
        </ol>
        <ul>
          <li>The connection lasts 60 days and renews itself while the app runs now and then. Once it has ended, reconnect.</li>
          <li>
            In Instagram, allow others to download your Reels. Otherwise Threads can't get the video.
          </li>
          <li>
            Instagram also doesn't give out a video that has copyrighted sound. Post that one on Threads by hand.
          </li>
        </ul>
      </>
    ),
  },
  {
    id: 'upload',
    title: 'Upload',
    screen: 'upload',
    about: 'Send a finished video to YouTube, Facebook, Instagram and Threads, now or at a set time.',
    body: (
      <>
        <ol>
          <li>Choose one or more video files, or drop them in.</li>
          <li>
            Tick where to <strong>post</strong> it. Only YouTube is ticked for you. To use the others, first{' '}
            <a href="/help/meta">connect them</a>.
          </li>
          <li>Give it a title. Instagram and Threads show no title, only their own text.</li>
          <li>Threads is only possible together with Instagram, because it gets the video from there.</li>
          <li>
            To send the same video to more of your channels, tick them under <strong>Also post on</strong>. To share one
            post with other accounts, use <strong>Collaborators</strong>. If you pick nothing, it goes only to the
            channel you chose.
          </li>
          <li>
            For a first version of the title, description and tags, open <strong>Suggest with AI</strong> and give it
            your captions, script or notes, typed in or as attached files. Pick the
            language to write in: English, Hindi, Hinglish, or the same as the video.
          </li>
          <li>Add a description, tags, a thumbnail and the other details if you want them.</li>
          <li>
            Pick <strong>Publish now</strong> with a privacy setting, or <strong>Schedule for later</strong> with a
            date and time.
          </li>
          <li>Check the summary, then press the button under it.</li>
        </ol>
        <ul>
          <li>On YouTube, videos are private unless you change that. The others have no private option.</li>
          <li>
            Facebook takes upright 9:16 videos of 3 to 90 seconds. Instagram takes 3 seconds to 15 minutes, up to 300 MB. Threads takes up to 5 minutes. If
            a video doesn't fit, use <strong>Prepare for Reels</strong> in <a href="/edit">Edit</a>.
          </li>
          <li>
            <strong>Copy without music</strong> is a second file for every platform but YouTube, for when the music is only
            cleared there.
          </li>
          <li>Category, playlist and language are remembered for each channel after an upload.</li>
          <li>
            At the set time, YouTube and Facebook publish the video themselves. Instagram and Threads can't do that, so this app has to
            be running then: see <a href="/help/queue">Queue</a>.
          </li>
          <li>Keep the page open while a video uploads. The other screens still work.</li>
        </ul>
        <h3>Several videos at once</h3>
        <ul>
          <li>
            Each video becomes a post of its own. Open it in the <strong>Videos</strong> list to give it a title, texts,
            thumbnail and collaborators. AI suggestions, notes and attached files stay with the video you gave them to.
          </li>
          <li>
            Parts marked <strong>All videos</strong>, such as where they go and privacy, are the same for each of them.
            If you schedule them, every video needs a time of its own.
          </li>
          <li>
            Nothing is sent until every video is ready. Then they go one by one, and you can stop after the current one.
            If one fails, the others still go, and you can go back to the ones that weren&apos;t sent.
          </li>
        </ul>
        <h3>More channels, or one shared post</h3>
        <ul>
          <li>
            <strong>Also post on</strong> makes a separate post on each ticked channel, with the same video, texts and
            time. It goes to the platforms you ticked that are connected there. Each post is in the Queue of its own
            channel. If one channel wouldn't take the video, nothing is sent anywhere.
          </li>
          <li>
            <strong>Collaborators</strong> are invited to the post of the channel you chose. It shows on their account
            too once they accept, in Instagram or on Facebook. This app doesn't accept for them, and doesn't show who
            accepted.
          </li>
          <li>
            Instagram takes up to 3 usernames for a Reel. Facebook takes other Pages, not profiles, by their Page ID,
            and up to 10 invitations in 24 hours. Your own connected channels need no typing.
          </li>
          <li>If a Facebook invitation fails, the Reel is still posted. Invite the Page on Facebook then.</li>
          <li>
            If Instagram refuses a collaborator, it may refuse the whole post. Take that name out and send it again.
          </li>
          <li>YouTube and Threads have no collaborators here.</li>
        </ul>
      </>
    ),
  },
  {
    id: 'queue',
    title: 'Queue',
    screen: 'queue',
    about: "Schedule a batch of videos into a channel's daily posting times, and see what is scheduled and published.",
    body: (
      <>
        <h3>Add posts</h3>
        <ol>
          <li>
            In <a href="/admin">Admin</a>, give the channel a video folder and daily posting times.
          </li>
          <li>
            In that folder, make one folder for each video, with the video and a text file named{' '}
            <code>post.yaml</code>:
            <pre>{POST_YAML}</pre>
          </li>
          <li>
            In Queue, press <strong>Add posts</strong>, pick the posts and press <strong>Show the plan</strong>. Each
            post takes the next free posting time, the same on all its platforms.
          </li>
          <li>
            If the plan is right, press <strong>Schedule</strong>. Nothing is uploaded before that.
          </li>
        </ol>
        <p>
          Without a <code>platforms</code> line, a post goes to YouTube only. Nobody sees the videos before their times. Keep the app running while they upload. A video that was already
          sent from the queue is skipped, even if its folder was renamed.
        </p>
        <h3>Posts that wait on this computer</h3>
        <ul>
          <li>
            Instagram and Threads can't hold a post for later, and Facebook takes one at most 29 days ahead. Until then, the app keeps
            it and sends it while it is running.
          </li>
          <li>
            To post with the app closed, turn on <strong>Send waiting posts when the app is closed</strong> in{' '}
            <a href="/admin">Admin</a>. It is there on Windows once an Instagram account is connected. The PC may sleep, but
            not be shut down, and you have to stay signed in to Windows.
          </li>
          <li>
            For that, Windows must allow wake timers: Control Panel, Power Options, Change plan settings, Change advanced
            power settings, Sleep, Allow wake timers.
          </li>
          <li>A post up to a day late is still sent. After that it waits for you.</li>
          <li>A Threads post goes out right after the Instagram one. If that fails, it waits until you have sent that again.</li>
          <li>Leave the video file where it is, and don't change it, until the post is out.</li>
        </ul>
        <h3>Follow your posts</h3>
        <ul>
          <li>
            <strong>Search</strong> looks in titles and folder names. <strong>Status</strong> and{' '}
            <strong>Platform</strong> show one kind of post. All also work in the week view.
          </li>
          <li>
            The <strong>Check</strong> button at the top asks each platform for every post's state. Until then you see what was last saved on this
            computer.
          </li>
          <li>
            <strong>Edit</strong> changes a YouTube video's details, and its publish time while it is still private. A
            waiting post has <strong>Change time</strong>. A Reel that is already on Facebook can only be changed there.
          </li>
          <li>
            Posts sent from the queue and from Upload are listed here. <a href="/videos">Videos</a> has everything on the
            YouTube channel.
          </li>
        </ul>
        <h3>What the states mean</h3>
        <dl>
          <dt>Scheduled</dt>
          <dd>On the platform, which publishes it at its time.</dd>
          <dt>Waiting</dt>
          <dd>On this computer. The app sends it at its time.</dd>
          <dt>Published</dt>
          <dd>Viewers can see it.</dd>
          <dt>Posted late</dt>
          <dd>Published after its time, for example because the PC was off.</dd>
          <dt>Uploaded</dt>
          <dd>On the platform, but not public: a private YouTube video, or a Reel still being processed.</dd>
          <dt>Too late</dt>
          <dd>More than a day late, so it was not sent. Post it now, change its time or remove it.</dd>
          <dt>Uploading</dt>
          <dd>Being sent now. If it was cut off, press <strong>Resolve</strong>.</dd>
          <dt>Needs check</dt>
          <dd>
            The platform didn't confirm the upload. Press <strong>Check now</strong> if it is there. If that doesn't
            settle it, press <strong>Resolve</strong>, look on the account, and say whether the video is there.
          </dd>
          <dt>Not sent</dt>
          <dd>Nothing was posted. Fix the cause shown, then press <strong>Try again</strong>.</dd>
        </dl>
      </>
    ),
  },
  {
    id: 'videos',
    title: 'Videos',
    screen: 'videos',
    about: 'Change the title, description, tags, category and publish time of videos and Shorts already on the channel, one or many at once.',
    body: (
      <>
        <ol>
          <li>
            For one video, press <strong>Edit</strong>, change it and press <strong>Keep for review</strong>.
          </li>
          <li>
            For a new thumbnail, press Edit. <strong>Choose image</strong> takes a picture you have.{' '}
            <strong>Pick a frame</strong> opens the video file on this computer: move to the picture you want and press{' '}
            <strong>Use this frame</strong>.
          </li>
          <li>
            For many, tick them and press <strong>Change together</strong>: replace words, add text to the end of
            descriptions, add tags or set the category.
          </li>
          <li>
            Or press <strong>Suggest with AI</strong> to get a new title, description and tags for each ticked video.
            You can attach files or images for it to use. Do this before Change together, because it replaces the tags and most of the description.
          </li>
          <li>
            <strong>Copy links</strong> copies the YouTube links of the ticked videos, one per line, ready to paste.
          </li>
          <li>
            To set publish times, tick private videos and press <strong>Schedule</strong>. Each gets the next free posting
            time of the channel, oldest upload first. For a time of its own, use Edit.
          </li>
          <li>
            Press <strong>Review and save</strong> in the bar at the bottom. It shows the old and new text of every video. Untick what you don't want.
          </li>
          <li>
            Press <strong>Save to YouTube</strong> in the same bar. Nothing on YouTube changes before that.
          </li>
        </ol>
        <h3>What AI writes from</h3>
        <ul>
          <li>
            The video's captions on YouTube, its current text, your notes and the files you attach. Nothing else. If that
            is too little, it says so instead of guessing: press Edit and add notes or a file.
          </li>
          <li>
            Files attached for many videos are used for all of them. For a file about one video, press Edit on that video.
          </li>
          <li>Numbers and links that are not in that text are pointed out. AI can still get a name or a fact wrong.</li>
          <li>For each image you see what AI saw in it. Numbers it read in an image are pointed out too, so check them.</li>
          <li>You have to tick each AI suggestion in the review, so read it first.</li>
          <li>
            <strong>Write in</strong> sets the language: English, Hindi, Hinglish, or the same as the video. The video and
            your files can be in another language.
          </li>
          <li>Lines with a link in your current description are kept.</li>
        </ul>
        <h3>Good to know</h3>
        <ul>
          <li>YouTube only schedules a private video that was never public.</li>
          <li>
            Private and scheduled videos can be changed too. YouTube doesn't offer apps a way to handle videos left as{' '}
            <strong>Draft</strong> in YouTube Studio: open the draft there and save it as Private first.
          </li>
          <li>
            YouTube's normal daily limit is enough to save about 190 videos, or about 33 if AI also reads their
            captions. When it runs out, unsaved changes stay on this screen. It resets at midnight Pacific Time.
          </li>
          <li>
            <strong>Search</strong> looks in titles, descriptions and tags. You can also show only one visibility, or
            only videos with no description or tags. The filters use what is on YouTube now.
          </li>
          <li>A bulk change only goes to ticked videos you can see. Ticked videos hidden by a filter stay as they are.</li>
          <li>
            A thumbnail has to be a JPEG or PNG image up to 50 MB, and YouTube only takes your own if the channel is
            verified. It can take a while before YouTube shows it everywhere.
          </li>
          <li>Unsaved changes are lost if you reload or close the page.</li>
          <li>If a video was changed on YouTube in the meantime, it is not overwritten. Press Load again.</li>
        </ul>
      </>
    ),
  },
  {
    id: 'comments',
    title: 'Comments',
    screen: 'comments',
    about: 'Find comments with no reply yet and answer them as the selected channel.',
    body: (
      <>
        <ol>
          <li>
            Press <strong>Scan channel</strong> to list the videos that have unanswered comments, and pick one. Or
            paste a video link.
          </li>
          <li>
            Type a reply, or press <strong>Draft with AI</strong> for an AI suggestion you can change.
          </li>
          <li>
            Press <strong>Post reply</strong>, or <strong>Skip</strong>.
          </li>
        </ol>
        <ul>
          <li>Nothing is posted until you press Post reply.</li>
          <li>It looks at the 100 newest comments of each video, and leaves out your own.</li>
          <li>
            Drafts need an AI provider: see <a href="/help/ai">AI suggestions</a>. Without one you can still type
            replies.
          </li>
        </ul>
      </>
    ),
  },
  {
    id: 'edit',
    title: 'Edit',
    screen: 'edit',
    about: 'Work on video files on this computer before you upload them. The original file is kept.',
    body: (
      <>
        <p>
          Give the full path of the file, such as <code>D:\videos\clip.mp4</code>, and a path for the result. If a
          file is already at the result's path, it is replaced. After an edit, the next tool offers the new file as its
          input.
        </p>
        <dl>
          <dt>Trim</dt>
          <dd>Keeps one part of a video.</dd>
          <dt>Join clips</dt>
          <dd>Puts clips end to end. Clips that differ are converted to match the first one.</dd>
          <dt>Silence-cut</dt>
          <dd>Removes the quiet parts.</dd>
          <dt>Captions</dt>
          <dd>Writes what is said to an .srt subtitle file, without sending the video anywhere.</dd>
          <dt>Find clips</dt>
          <dd>
            Reads an .srt file, suggests moments of 15 to 60 seconds for Shorts, and cuts the ones you pick into new
            files. Needs an AI provider: see <a href="/help/ai">AI suggestions</a>.
          </dd>
          <dt>Burn captions</dt>
          <dd>Draws an .srt file onto the picture, so viewers can't turn it off.</dd>
          <dt>Add music</dt>
          <dd>Puts a music file under the video, looped or cut to its length.</dd>
          <dt>Prepare for Reels</dt>
          <dd>
            Makes an upright 1080 x 1920 .mp4 that Shorts, Facebook and Instagram take. A wide video goes on a blurred copy
            of itself. It doesn't shorten the video: use Trim for that.
          </dd>
          <dt>Thumbnail</dt>
          <dd>
            Saves one frame as an image, with a few words on it if you like. Press Show frames to choose from, and click
            one.
          </dd>
        </dl>
        <p className="hint">
          These need ffmpeg installed. Captions also needs <code>pip install -e ".[captions]"</code>, and downloads a
          speech model the first time.
        </p>
      </>
    ),
  },
  {
    id: 'ai',
    title: 'AI suggestions',
    about: 'Drafts replies, video details and clip ideas. You check everything, and nothing is posted by itself.',
    body: (
      <>
        <p>
          Claude Code works without a key if it is installed and signed in. For another provider, copy{' '}
          <code>.env.example</code> to <code>.env</code>, fill in one of these, and restart the app:
        </p>
        <dl>
          <dt>Google Gemini</dt>
          <dd>
            <code>GEMINI_API_KEY</code>
          </dd>
          <dt>OpenAI</dt>
          <dd>
            <code>OPENAI_API_KEY</code>
          </dd>
          <dt>Groq</dt>
          <dd>
            <code>GROQ_API_KEY</code>
          </dd>
          <dt>OpenRouter</dt>
          <dd>
            <code>OPENROUTER_API_KEY</code>
          </dd>
          <dt>Your own computer</dt>
          <dd>
            <code>LOCAL_AI_URL</code> and <code>LOCAL_AI_MODEL</code>, for Ollama or LM Studio
          </dd>
        </dl>
        <ul>
          <li>
            With more than one set up, the next is tried when one fails. <code>AI_PROVIDERS</code> sets which to use
            and in what order.
          </li>
          <li>
            Run <code>reelmanch ai status</code> to see what is set up.
          </li>
          <li>
            To attach images, the model must be able to read them. If it can't, you get a message and no suggestion.
          </li>
          <li>Some providers charge for use. Check their prices first.</li>
        </ul>
      </>
    ),
  },
  {
    id: 'analytics',
    title: 'Analytics',
    screen: 'analytics',
    about: "See the selected channel's totals for the last 1 to 365 days.",
    body: (
      <ul>
        <li>It opens with the last 28 days. Pick another range, or type a number of days and press Show.</li>
        <li>You get views, watch time, subscribers gained and lost, likes and comments.</li>
        <li>The range ends yesterday, and YouTube's newest numbers can be a day or two behind.</li>
      </ul>
    ),
  },
  {
    id: 'admin',
    title: 'Admin',
    screen: 'admin',
    about: 'Add your channels, sign them in and change their settings.',
    body: (
      <ul>
        <li>
          <strong>Edit</strong> changes a channel's name, video folder, posting times, timezone and YouTube channel
          ID. Its key, the short name for the command line, can't be changed.
        </li>
        <li>The video folder and daily posting times are only for the posting queue.</li>
        <li>
          Under Edit, <strong>Move up</strong> changes the order. The first channel is the default.
        </li>
        <li>
          <strong>Remove</strong>, also there, takes a channel out of this app only. Nothing changes on YouTube, and its saved
          sign-in and post history stay on this computer. The last channel can't be removed.
        </li>
        <li>
          Each sign-in is checked with Google when you open Admin. If one says{' '}
          <strong>Sign-in expired</strong>, press <strong>Sign in again</strong>.
        </li>
        <li>
          <strong>Facebook and Instagram</strong>, under Edit, connects or disconnects a channel's Page, and{' '}
          <strong>Threads</strong> its Threads account. See{' '}
          <a href="/help/meta">how to connect</a>.
        </li>
      </ul>
    ),
  },
  {
    id: 'privacy',
    title: 'Your data',
    about: `${APP_NAME} runs on this computer. It has no account of its own and no online server.`,
    body: (
      <ul>
        <li>
          Sign-ins are saved in the <code>secrets</code> folder, and channels in <code>channels.yaml</code>.
        </li>
        <li>Videos go only to the platforms you pick: YouTube, Facebook, Instagram or Threads. Replies go only to YouTube.</li>
        <li>
          A video that waits for its time after an Upload is kept in this app's data folder and deleted once it is sent.
        </li>
        <li>
          Text goes to your AI provider only when you ask for a draft, details or clips: the comment, the captions or
          notes you gave, the files you attached, or on the Videos screen a video's captions and current text. Video
          files are never sent to it.
        </li>
      </ul>
    ),
  },
]

export default function Help() {
  const [screen, wanted] = usePath()
  const topic = (screen === 'help' && TOPICS.find((t) => t.id === wanted)) || TOPICS[0]

  return (
    <>
      <PageHeader title="Help">What each screen does and how to use it.</PageHeader>

      <div className="split help-layout">
        <nav className="help-index" aria-label="Help topics">
          {TOPICS.map((t) => (
            <a key={t.id} href={`/help/${t.id}`} aria-current={t === topic ? 'page' : undefined}>
              {t.title}
            </a>
          ))}
        </nav>

        <section className="panel help">
          <div className="help-head">
            <h2>{topic.title}</h2>
            {topic.screen && (
              <a href={`/${topic.screen}`}>Open {topic.screen[0].toUpperCase() + topic.screen.slice(1)}</a>
            )}
          </div>
          <p>{topic.about}</p>
          {topic.body}
        </section>
      </div>
    </>
  )
}
