# Test fixtures

`speech_idempotency.ogg` is a 12-second synthetic speech clip (ffmpeg `flite` filter,
voice `slt`, Opus in Ogg). No person was recorded. It says:

> We generate an idempotency key before the first attempt. The provider returns the
> original result when the same charge is sent again. Um, then we record the outcome
> under a unique constraint in the same transaction.

It is used to run a real recording through normalization, speech detection, delivery
measurements and the evidence report, and as the simulated microphone in the browser
tests. To regenerate it:

```
ffmpeg -f lavfi -i "flite=text='<the text above>':voice=slt" -ar 16000 -ac 1 \
  -c:a libopus -b:a 24k tests/fixtures/speech_idempotency.ogg
```
