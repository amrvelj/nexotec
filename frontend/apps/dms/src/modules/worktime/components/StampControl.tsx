import { useEffect, useRef } from 'react'
import { Alert, Box, Button, Popover, Stack, VisuallyHidden } from '@mantine/core'
import { useMediaQuery } from '@mantine/hooks'
import { useTranslation } from 'react-i18next'
import { semantic, slate, white } from '@nexotec/ui-kit'
import { offerOf, stampTime, useMyStamp, useStamping, type MyStamp, type StampOffer } from '../myStamp'
import { AfterStampDialogs } from './AfterStampDialogs'
import { StampPhoneButton } from './StampPhoneButton'

/** From here the top bar has room for «Gehen · da seit 07:28»; below it says «Gehen 07:28». */
const ROOMY_QUERY = '(min-width: 1440px)'

/** How long a button that has just changed its meaning takes no press. */
const SETTLING_MS = 2000

type Shape = 'bar' | 'phone'

/** «Kommen» / «Gehen» for who stamps (KAN-1876): in the desktop's top bar (Z.04), and as wide as the phone's column on
 * top of its first screen (Z.12, Z.13). */
export function StampControl({ shape = 'bar' }: { shape?: Shape }) {
  const stamp = useMyStamp()
  // What one person was told is not the next one's, and the shell outlives a switch of the Betrieb.
  return <Stamp key={`${stamp.dealershipId}:${stamp.userId}`} stamp={stamp} shape={shape} />
}

export interface StampButtonProps {
  offer: StampOffer
  /** The whole of it, for who does not see the button. */
  label: string
  sending: boolean
  onPress: () => void
}

function Stamp({ stamp, shape }: { stamp: MyStamp; shape: Shape }) {
  const { t } = useTranslation()
  const { stamp: send, sending, done, refusal, clear, after, setAfter } = useStamping(stamp)
  const { offer } = stamp
  const settled = useSettled(offer?.direction)

  const press = () => {
    if (!offer || sending || !settled()) return
    // Midnight has passed since the button was drawn: what it says is no longer on offer.
    if (offerOf(stamp.state, new Date())?.direction !== offer.direction) return stamp.refetch()
    void send(offer)
  }

  const button = offer && {
    offer,
    label: offer.direction === 'come' ? t('shell.stamp.come') : t('shell.stamp.goSince', { time: offer.since }),
    sending,
    onPress: press,
  }
  const refused = refusal && (
    <Alert color="red" role="alert" withCloseButton closeButtonLabel={t('common.dismiss')} onClose={clear}>
      {refusal.text}
    </Alert>
  )
  return (
    <>
      {shape === 'phone' && (button || refused) && (
        <Stack gap="sm" data-stamp>
          {button && <StampPhoneButton {...button} />}
          {refused}
        </Stack>
      )}
      {shape === 'bar' && (button || refused) && (
        <Popover opened={refusal !== null} onClose={clear} closeOnClickOutside={false} position="bottom-end" width={320} shadow="md" withinPortal>
          <Popover.Target>
            {/* The refusal hangs here: it may be the very one that takes the button away. */}
            <Box data-stamp style={{ flexShrink: 0 }}>
              {button && <BarButton {...button} />}
            </Box>
          </Popover.Target>
          <Popover.Dropdown p={0} style={{ borderColor: slate[2] }}>
            {refused}
          </Popover.Dropdown>
        </Popover>
      )}
      {/* The button's own words change under the finger; whoever does not see it is told what was written. */}
      <VisuallyHidden aria-live="polite" data-stamp-told>
        {done && (done.endedAt ? t('shell.stamp.went', { time: stampTime(done.endedAt) }) : t('shell.stamp.came', { time: stampTime(done.startedAt) }))}
      </VisuallyHidden>
      {after && (
        <AfterStampDialogs
          dealershipId={stamp.dealershipId}
          after={after}
          // An answer that comes late leaves alone what a stamp since then asks.
          onChange={(next) => setAfter((now) => (now === after ? next : now))}
        />
      )}
    </>
  )
}

function BarButton({ offer, label, sending, onPress }: StampButtonProps) {
  const { t } = useTranslation()
  const roomy = useMediaQuery(ROOMY_QUERY, false, { getInitialValueInEffect: false })
  const go = offer.direction === 'go' ? offer : null
  return (
    <Button
      size="sm"
      variant="default"
      aria-label={label}
      loading={sending}
      onClick={onPress}
      leftSection={go && <Box aria-hidden w={8} h={8} style={{ borderRadius: '50%', backgroundColor: semantic.success.ink }} />}
      vars={() => ({
        root: {
          '--button-bg': go ? semantic.success.surface : white,
          '--button-hover': go ? semantic.success.border : semantic.success.surface,
          '--button-color': semantic.success.ink,
          '--button-bd': `1px solid ${semantic.success.border}`,
        },
      })}
    >
      {go && !roomy ? t('shell.stamp.goShort', { time: go.since }) : label}
    </Button>
  )
}

/**
 * False for two seconds after the button turned from «Kommen» to «Gehen» or back, whatever turned it: the second
 * tap of a double tap, or a press begun while a refetch (the window has just come forward) changed the
 * words under the pointer, must never stamp the other way.
 */
function useSettled(direction: 'come' | 'go' | undefined): () => boolean {
  const shown = useRef(direction)
  const turnedAt = useRef<number | null>(null)
  useEffect(() => {
    if (shown.current && direction && shown.current !== direction) turnedAt.current = Date.now()
    shown.current = direction
  }, [direction])
  return () => turnedAt.current === null || Date.now() - turnedAt.current >= SETTLING_MS
}
