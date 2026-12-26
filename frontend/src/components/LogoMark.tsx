/**
 * The logo mark: a map pin wearing a graduation cap ("where" + "college").
 * Decorative, because the name is always written next to it. The pin takes the
 * text color and the cap takes the accent. Same shapes as images/logo/.
 */
export default function LogoMark() {
  return (
    <svg className="logo-mark" viewBox="0 0 120 120" aria-hidden="true" focusable="false">
      <path
        className="logo-mark-pin"
        fillRule="evenodd"
        d="M60 54L87.7 42.3A34 34 0 0 1 87 82.6L62.4 116Q60 119 57.6 116L33 82.6A34 34 0 0 1 32.3 42.3ZM60 57a12 12 0 1 0 0 24a12 12 0 1 0 0 -24Z"
      />
      <path
        className="logo-mark-cap"
        d="M60 5L112 27L106.5 29.3V52L110 70H98L101.5 52V31.4L60 49L8 27Z"
      />
    </svg>
  )
}
