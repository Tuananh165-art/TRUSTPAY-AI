# Vietnamese speech fixture provenance

`vi_amount_1230000.wav` is synthetic audio generated locally on 2026-12-02 from the transcript `Tôi muốn chuyển một triệu hai trăm ba mươi nghìn đồng.`.

- TTS: Piper `piper-tts` 1.8.0, voice `vi_VN-vais1000-medium`, repository revision `v1.0.0`, `length_scale=1.2`, `sentence_silence=0.4`.
- Voice model: [Piper voice model card](https://huggingface.co/rhasspy/piper-voices/blob/v1.0.0/vi/vi_VN/vais1000/medium/MODEL_CARD). The card identifies the VAI S-1000 Vietnamese corpus under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
- Voice model SHA-256: `EC7C89E2C85F4D1EDC24B6120C18AAF1BDA614F06B511567EB9C7C0DE15E2DAB`.
- WAV: mono, 16-bit, 22,050 Hz, 2.345 seconds; SHA-256: `880C689E22242AD37E47768C3E26970AF7259145FE5DD9358EB43AD52A9A2B84`.

This fixture is intended for the strict CPU acceptance test. Mock transcript fallback is not used as evidence.


# Vietnamese receipt fixture provenance

`vi_receipt_999000.png` is a synthetic Vietnamese receipt rendered locally for CPU OCR verification. It contains merchant `TechShop VN`, date `28/11/2026`, and total `999.000 đ`; the acceptance test compares it with expected `1.230.000 VND` and requires user review.

- Renderer: Pillow with a locally installed Arial font; no real receipt or personal data.
- OCR: PaddleOCR 3.7.0 with PaddlePaddle CPU 3.2.0; model files were cached under the ignored workspace `.cache`.
- PNG SHA-256: `F0443B0CF3B4BE729C69A0DF940DAE3C54A5D7CE64BEB878C928D62C02B14E89`.
