import { useRef, type PointerEvent } from 'react'
import { Button, Group, Stack, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { radius, slate, white } from '@nexotec/ui-kit'

const WIDTH = 900
const HEIGHT = 300

/** A signature drawn with the finger (KAN-1777, the trial only; the product's own field is HO-06's). */
export function SignatureField({ label, onChange }: { label: string; onChange: (image: Blob | null) => void }) {
  const { t } = useTranslation()
  const canvas = useRef<HTMLCanvasElement>(null)
  const drawing = useRef(false)

  const point = (event: PointerEvent<HTMLCanvasElement>): [number, number] => {
    const box = event.currentTarget.getBoundingClientRect()
    return [((event.clientX - box.left) / box.width) * WIDTH, ((event.clientY - box.top) / box.height) * HEIGHT]
  }
  const start = (event: PointerEvent<HTMLCanvasElement>) => {
    const context = event.currentTarget.getContext('2d')
    if (!context) return
    event.currentTarget.setPointerCapture(event.pointerId)
    drawing.current = true
    context.strokeStyle = slate[9]
    context.lineWidth = 5
    context.lineCap = 'round'
    context.beginPath()
    context.moveTo(...point(event))
  }
  const move = (event: PointerEvent<HTMLCanvasElement>) => {
    const context = event.currentTarget.getContext('2d')
    if (!drawing.current || !context) return
    context.lineTo(...point(event))
    context.stroke()
  }
  const stop = () => {
    if (!drawing.current) return
    drawing.current = false
    canvas.current?.toBlob(onChange, 'image/png')
  }
  const clear = () => {
    canvas.current?.getContext('2d')?.clearRect(0, 0, WIDTH, HEIGHT)
    onChange(null)
  }

  return (
    <Stack gap={4}>
      <Group justify="space-between">
        <Text size="sm" fw={500}>{label}</Text>
        <Button variant="subtle" size="compact-sm" onClick={clear} aria-label={t('handoverTrial.create.clearOf', { label })}>
          {t('handoverTrial.create.clear')}
        </Button>
      </Group>
      <canvas
        ref={canvas}
        width={WIDTH}
        height={HEIGHT}
        role="img"
        aria-label={label}
        onPointerDown={start}
        onPointerMove={move}
        onPointerUp={stop}
        onPointerCancel={stop}
        style={{
          width: '100%', background: white, border: `1px solid ${slate[3]}`, borderRadius: radius.md, touchAction: 'none',
        }}
      />
    </Stack>
  )
}
