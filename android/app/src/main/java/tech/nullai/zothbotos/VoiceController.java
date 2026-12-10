package tech.nullai.zothbotos;

import android.content.Context;
import android.content.Intent;
import android.os.Bundle;
import android.speech.RecognitionListener;
import android.speech.RecognizerIntent;
import android.speech.SpeechRecognizer;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;

import java.util.ArrayList;
import java.util.Locale;

/**
 * Native Android speech-to-text controller for Zoth Bot OS.
 * Android System WebView lacks Web Speech API support, so this controller wires
 * SpeechRecognizer (live partial results) with a RecognizerIntent fallback.
 */
public final class VoiceController {

    public interface Callback {
        void onVoiceStateChanged(boolean listening, @Nullable String statusMessage);
        void onVoiceTranscript(@NonNull String transcript, boolean isFinal);
        void onVoiceRmsChanged(float normalizedLevel);
        void onRequestIntentFallback(@NonNull Intent recognizerIntent);
    }

    private final Context appContext;
    private final Callback callback;
    private SpeechRecognizer speechRecognizer;
    private boolean isListening = false;
    private long lastRmsEmitMs = 0L;

    public VoiceController(@NonNull Context context, @NonNull Callback callback) {
        this.appContext = context.getApplicationContext();
        this.callback = callback;
    }

    public boolean isNativeVoiceAvailable() {
        return SpeechRecognizer.isRecognitionAvailable(appContext)
                || createRecognizerIntent().resolveActivity(appContext.getPackageManager()) != null;
    }

    public boolean isListening() {
        return isListening;
    }

    @NonNull
    public Intent createRecognizerIntent() {
        Intent intent = new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH);
        intent.putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM);
        intent.putExtra(RecognizerIntent.EXTRA_LANGUAGE, Locale.getDefault());
        intent.putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true);
        intent.putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1);
        intent.putExtra(RecognizerIntent.EXTRA_PROMPT, "Speak your Zoth Bot prompt…");
        intent.putExtra(RecognizerIntent.EXTRA_CALLING_PACKAGE, appContext.getPackageName());
        return intent;
    }

    public void startListening() {
        if (isListening) {
            stopListening();
            return;
        }

        if (!SpeechRecognizer.isRecognitionAvailable(appContext)) {
            Intent fallback = createRecognizerIntent();
            if (fallback.resolveActivity(appContext.getPackageManager()) != null) {
                callback.onVoiceStateChanged(true, "Listening via Android voice sheet…");
                callback.onRequestIntentFallback(fallback);
            } else {
                callback.onVoiceStateChanged(false, "Speech recognition service unavailable on this device");
            }
            return;
        }

        try {
            if (speechRecognizer == null) {
                speechRecognizer = SpeechRecognizer.createSpeechRecognizer(appContext);
                speechRecognizer.setRecognitionListener(new RecognitionListener() {
                    @Override
                    public void onReadyForSpeech(Bundle params) {
                        isListening = true;
                        callback.onVoiceStateChanged(true, "Listening… speak your prompt");
                    }

                    @Override
                    public void onBeginningOfSpeech() {
                    }

                    @Override
                    public void onRmsChanged(float rmsdB) {
                        long now = System.currentTimeMillis();
                        if (now - lastRmsEmitMs >= 80L) {
                            lastRmsEmitMs = now;
                            callback.onVoiceRmsChanged(AppPreferences.normalizeRmsDb(rmsdB));
                        }
                    }

                    @Override
                    public void onBufferReceived(byte[] buffer) {
                    }

                    @Override
                    public void onEndOfSpeech() {
                        isListening = false;
                        callback.onVoiceStateChanged(false, "Processing speech…");
                    }

                    @Override
                    public void onError(int error) {
                        isListening = false;
                        if (error == SpeechRecognizer.ERROR_NO_MATCH || error == SpeechRecognizer.ERROR_SPEECH_TIMEOUT) {
                            callback.onVoiceStateChanged(false, "");
                            return;
                        }
                        if (error == SpeechRecognizer.ERROR_CLIENT || error == SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS) {
                            callback.onVoiceStateChanged(false, mapError(error));
                            return;
                        }
                        // On recognizer service failures, gracefully offer Android's built-in voice modal
                        Intent fallback = createRecognizerIntent();
                        if ((error == SpeechRecognizer.ERROR_RECOGNIZER_BUSY || error == SpeechRecognizer.ERROR_SERVER)
                                && fallback.resolveActivity(appContext.getPackageManager()) != null) {
                            callback.onRequestIntentFallback(fallback);
                            return;
                        }
                        callback.onVoiceStateChanged(false, mapError(error));
                    }

                    @Override
                    public void onResults(Bundle results) {
                        isListening = false;
                        String text = extractTopTranscript(results);
                        if (text != null && !text.isEmpty()) {
                            callback.onVoiceTranscript(text, true);
                        }
                        callback.onVoiceStateChanged(false, "");
                    }

                    @Override
                    public void onPartialResults(Bundle partialResults) {
                        String text = extractTopTranscript(partialResults);
                        if (text != null && !text.isEmpty()) {
                            callback.onVoiceTranscript(text, false);
                        }
                    }

                    @Override
                    public void onEvent(int eventType, Bundle params) {
                    }
                });
            }

            isListening = true;
            speechRecognizer.startListening(createRecognizerIntent());
        } catch (Exception ex) {
            isListening = false;
            Intent fallback = createRecognizerIntent();
            if (fallback.resolveActivity(appContext.getPackageManager()) != null) {
                callback.onRequestIntentFallback(fallback);
            } else {
                callback.onVoiceStateChanged(false, "Unable to start microphone: " + ex.getMessage());
            }
        }
    }

    public void stopListening() {
        isListening = false;
        if (speechRecognizer != null) {
            try {
                speechRecognizer.stopListening();
            } catch (Exception ignored) {
            }
        }
        callback.onVoiceStateChanged(false, "");
    }

    public void handleFallbackResult(@Nullable Intent data) {
        isListening = false;
        if (data != null) {
            ArrayList<String> matches = data.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS);
            if (matches != null && !matches.isEmpty() && matches.get(0) != null) {
                String text = matches.get(0).trim();
                if (!text.isEmpty()) {
                    callback.onVoiceTranscript(text, true);
                }
            }
        }
        callback.onVoiceStateChanged(false, "");
    }

    public void destroy() {
        isListening = false;
        if (speechRecognizer != null) {
            try {
                speechRecognizer.cancel();
                speechRecognizer.destroy();
            } catch (Exception ignored) {
            }
            speechRecognizer = null;
        }
    }

    @Nullable
    private static String extractTopTranscript(@Nullable Bundle bundle) {
        if (bundle == null) return null;
        ArrayList<String> matches = bundle.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION);
        if (matches != null && !matches.isEmpty() && matches.get(0) != null) {
            return matches.get(0).trim();
        }
        return null;
    }

    @NonNull
    private static String mapError(int code) {
        switch (code) {
            case SpeechRecognizer.ERROR_AUDIO:
                return "Microphone audio error";
            case SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS:
                return "Microphone permission required";
            case SpeechRecognizer.ERROR_NETWORK:
            case SpeechRecognizer.ERROR_NETWORK_TIMEOUT:
                return "Speech recognition network unavailable";
            case SpeechRecognizer.ERROR_SERVER:
                return "Speech service error";
            default:
                return "Voice capture cancelled";
        }
    }
}
