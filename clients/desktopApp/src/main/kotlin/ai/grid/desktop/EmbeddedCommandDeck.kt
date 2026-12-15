package ai.grid.desktop

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.multiplatform.webview.cookie.Cookie
import com.multiplatform.webview.web.LoadingState
import com.multiplatform.webview.web.WebContent
import com.multiplatform.webview.web.WebView
import com.multiplatform.webview.web.defaultWebViewFactory
import com.multiplatform.webview.web.rememberWebViewNavigator
import com.multiplatform.webview.web.rememberWebViewState
import dev.datlag.kcef.KCEF
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.cef.CefApp
import java.awt.Desktop
import java.io.File
import java.net.URI
import java.net.http.HttpClient
import java.net.http.HttpRequest
import java.net.http.HttpResponse
import java.time.Duration

internal data class EmbeddedWebSession(
    val token: String,
    val expiresIn: Int,
)

internal fun embeddedBrowserHome(): File {
    val base = System.getenv("LOCALAPPDATA")?.takeIf { it.isNotBlank() }
        ?: System.getenv("XDG_CACHE_HOME")?.takeIf { it.isNotBlank() }
        ?: System.getProperty("user.home")
    return File(base, "GRID").also {
        runCatching { it.mkdirs() }
    }
}

/**
 * Initialize the embedded JCEF/CEF runtime once. When the app runs on JetBrains
 * Runtime with bundled JCEF this returns immediately; otherwise KCEF downloads
 * and caches its runtime bundle under the user's GRID data folder.
 */
internal suspend fun initEmbeddedBrowser(
    onStatus: (String) -> Unit,
    onProgress: (Float?) -> Unit,
    onError: (String) -> Unit,
) {
    onStatus("Preparing embedded browser…")
    onProgress(null)
    val installDir = File(embeddedBrowserHome(), "kcef-bundle")
    val ready = CompletableDeferred<Unit>()
    var failure: String? = null
    KCEF.init(
        builder = {
            installDir(installDir)
            progress {
                onLocating {
                    onStatus("Locating embedded browser runtime…")
                }
                onDownloading { value ->
                    onProgress(value.coerceIn(0f, 1f))
                    onStatus(
                        "Downloading embedded browser runtime " +
                            "${(value.coerceIn(0f, 1f) * 100).toInt()}%"
                    )
                }
                onExtracting {
                    onProgress(null)
                    onStatus("Extracting embedded browser runtime…")
                }
                onInstall {
                    onStatus("Installing embedded browser runtime…")
                }
                onInitializing {
                    onStatus("Starting embedded browser…")
                }
                onInitialized {
                    onProgress(null)
                    onStatus("Embedded browser ready")
                    if (!ready.isCompleted) ready.complete(Unit)
                }
            }
        },
        onError = { error ->
            val message = error?.message ?: "Embedded browser failed to start"
            failure = message
            onError(message)
            if (!ready.isCompleted) {
                ready.completeExceptionally(IllegalStateException(message))
            }
        },
        onRestartRequired = {
            val message = "Restart GRID to finish the embedded browser installation."
            failure = message
            onError(message)
            if (!ready.isCompleted) {
                ready.completeExceptionally(IllegalStateException(message))
            }
        },
    )
    failure?.let { throw IllegalStateException(it) }
    // KCEF.build() returns as soon as CefApp.getInstance() is created; the
    // native CEF app finishes initializing asynchronously. Wait for the JCEF
    // state machine to reach INITIALIZED so the first cookie write cannot race
    // CefApp startup.
    val deadline = System.currentTimeMillis() + 25_000L
    while (!ready.isCompleted && System.currentTimeMillis() < deadline) {
        val nativeReady = runCatching {
            CefApp.getState() == CefApp.CefAppState.INITIALIZED
        }.getOrDefault(false)
        if (nativeReady) {
            ready.complete(Unit)
            break
        }
        delay(100)
    }
    if (!ready.isCompleted) {
        val message = "Embedded browser initialization timed out"
        failure = message
        onError(message)
        throw IllegalStateException(message)
    }
    withTimeoutOrNull(5_000L) { ready.await() }
        ?: throw IllegalStateException("Embedded browser initialization timed out")
    onProgress(null)
    onStatus("Embedded browser ready")
}

internal fun shutdownEmbeddedBrowser() {
    runCatching { KCEF.disposeBlocking() }
}

/**
 * Exchange the desktop host bearer token for a normal GRID web session cookie.
 * The cookie is then injected into the embedded browser before the first page
 * loads, so the desktop never needs to consume a phone pairing code.
 */
internal suspend fun createEmbeddedWebSession(
    baseUrl: String,
    bearerToken: String,
): EmbeddedWebSession {
    val url = URI(baseUrl.trimEnd('/') + "/api/v1/web/session")
    val request = HttpRequest.newBuilder(url)
        .timeout(Duration.ofSeconds(10))
        .header("Authorization", "Bearer $bearerToken")
        .header("Content-Type", "application/json")
        .POST(HttpRequest.BodyPublishers.ofString("{}"))
        .build()
    val client = HttpClient.newBuilder()
        .connectTimeout(Duration.ofSeconds(5))
        .build()
    val response = client.send(request, HttpResponse.BodyHandlers.ofString())
    if (response.statusCode() != 200) {
        val detail = runCatching {
            Json.parseToJsonElement(response.body()).jsonObject["error"]?.jsonPrimitive?.contentOrNull
        }.getOrNull()
        throw IllegalStateException(
            detail ?: "Web session request failed (HTTP ${response.statusCode()})"
        )
    }
    val cookieHeader = response.headers().firstValue("Set-Cookie").orElse("")
    val token = cookieHeader
        .substringAfter("grid_web_session=", "")
        .substringBefore(";")
        .trim()
    if (token.isEmpty()) {
        throw IllegalStateException("Host did not return a web session cookie")
    }
    val expiresIn = runCatching {
        Json.parseToJsonElement(response.body()).jsonObject["expires_in"]?.jsonPrimitive?.intOrNull
    }.getOrNull() ?: cookieHeader
        .substringAfter("Max-Age=", "")
        .substringBefore(";")
        .trim()
        .toIntOrNull()
        ?: 3600
    return EmbeddedWebSession(token = token, expiresIn = expiresIn)
}

@Composable
internal fun EmbeddedCommandDeckScreen(
    baseUrl: String,
    token: String,
    cefReady: Boolean,
    cefStatus: String,
    cefProgress: Float?,
    cefError: String?,
    onRetryCef: () -> Unit,
    onClose: () -> Unit,
) {
    val cleanBase = baseUrl.trimEnd('/')
    val scope = rememberCoroutineScope()
    val state = rememberWebViewState(
        url = "$cleanBase/",
        extraSettings = {
            customUserAgentString = "GRID-Desktop-Embedded"
            desktopWebSettings.offScreenRendering = false
            desktopWebSettings.transparent = false
            desktopWebSettings.disablePopupWindows = true
        },
    )
    val navigator = rememberWebViewNavigator(scope)
    var sessionReady by remember { mutableStateOf(false) }
    var sessionError by remember { mutableStateOf<String?>(null) }
    var statusText by remember { mutableStateOf("Connecting to GRID host…") }
    var refreshTick by remember { mutableIntStateOf(0) }
    var refreshing by remember { mutableStateOf(false) }

    fun openExternal() {
        runCatching { Desktop.getDesktop().browse(URI("$cleanBase/")) }
    }

    LaunchedEffect(cefReady, cleanBase, token, refreshTick) {
        if (!cefReady) return@LaunchedEffect
        val wasReady = sessionReady
        if (!wasReady) {
            sessionReady = false
            sessionError = null
            statusText = "Connecting to GRID host…"
        } else {
            refreshing = true
        }
        try {
            val session = withContext(Dispatchers.IO) {
                createEmbeddedWebSession(cleanBase, token)
            }
            state.cookieManager.setCookie(
                "$cleanBase/",
                Cookie(
                    name = "grid_web_session",
                    value = session.token,
                    // Empty domain creates a host-only cookie; Chromium rejects
                    // an explicit Domain attribute for IP literals like 127.0.0.1.
                    domain = "",
                    path = "/",
                    expiresDate = System.currentTimeMillis() + session.expiresIn * 1000L,
                    isHttpOnly = true,
                    isSecure = cleanBase.startsWith("https://"),
                ),
            )
            val stored = state.cookieManager.getCookies("$cleanBase/")
            if (stored.none { it.name == "grid_web_session" }) {
                throw IllegalStateException("Embedded browser did not accept the session cookie")
            }
            sessionError = null
            if (wasReady) {
                delay(150)
                navigator.reload()
            }
            sessionReady = true
        } catch (error: Exception) {
            val message = error.message ?: "Could not connect to GRID host"
            if (wasReady) {
                statusText = message
            } else {
                sessionError = message
            }
        } finally {
            refreshing = false
        }
    }

    Column(
        Modifier
            .fillMaxSize()
            .background(Background),
    ) {
        Row(
            Modifier
                .fillMaxWidth()
                .height(52.dp)
                .background(Panel)
                .padding(horizontal = 14.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            DeckTopButton(
                label = "←  Native chat",
                accent = true,
                onClick = onClose,
            )
            Spacer(Modifier.width(14.dp))
            Column(Modifier.weight(1f)) {
                Text(
                    "COMMAND DECK",
                    color = GridGreen,
                    fontSize = 11.sp,
                    fontWeight = FontWeight.Bold,
                    letterSpacing = 2.2.sp,
                )
                Text(
                    "Embedded web workspace · avatar, Canvas, Life, DNA, Memory, Settings",
                    color = Muted,
                    fontSize = 10.sp,
                    maxLines = 1,
                )
            }
            if (refreshing) {
                CircularProgressIndicator(
                    modifier = Modifier.size(14.dp),
                    color = GridGreen,
                    strokeWidth = 2.dp,
                )
                Spacer(Modifier.width(8.dp))
            }
            DeckTopButton(
                label = "Refresh",
                onClick = { refreshTick += 1 },
                enabled = cefReady,
            )
            Spacer(Modifier.width(8.dp))
            DeckTopButton(
                label = "Open in browser ↗",
                onClick = { openExternal() },
            )
        }
        Box(
            Modifier
                .fillMaxWidth()
                .height(1.dp)
                .background(PanelRaised),
        )
        Box(
            Modifier
                .weight(1f)
                .fillMaxWidth(),
        ) {
            val currentSessionError = sessionError
            when {
                cefError != null -> DeckMessageCard(
                    title = "Embedded browser unavailable",
                    detail = cefError,
                    primaryLabel = "Try again",
                    onPrimary = onRetryCef,
                    secondaryLabel = "Open in browser",
                    onSecondary = { openExternal() },
                )
                !cefReady -> DeckLoadingCard(
                    title = "Starting embedded Command Deck",
                    status = cefStatus,
                    progress = cefProgress,
                    footnote = "The local browser runtime is stored under ${embeddedBrowserHome().absolutePath}",
                )
                currentSessionError != null -> DeckMessageCard(
                    title = "Cannot reach the GRID host",
                    detail = currentSessionError,
                    primaryLabel = "Retry",
                    onPrimary = { refreshTick += 1 },
                    secondaryLabel = "Back to native chat",
                    onSecondary = onClose,
                )
                sessionReady -> {
                    WebView(
                        state = state,
                        modifier = Modifier.fillMaxSize(),
                        captureBackPresses = false,
                        navigator = navigator,
                        // Use CEF's global request context so the HttpOnly
                        // session cookie injected above is visible to the page.
                        // The library's default desktop factory creates a
                        // per-browser context with a separate cookie jar.
                        factory = { param ->
                            val content = param.state.content
                            if (content is WebContent.Url) {
                                param.client.createBrowser(
                                    content.url,
                                    param.rendering,
                                    param.transparent,
                                )
                            } else {
                                defaultWebViewFactory(param)
                            }
                        },
                    )
                    val loading = state.loadingState
                    if (loading is LoadingState.Loading) {
                        LinearProgressIndicator(
                            progress = { loading.progress },
                            modifier = Modifier
                                .fillMaxWidth()
                                .height(2.dp)
                                .align(Alignment.TopCenter),
                            color = GridGreen,
                            trackColor = Color.Transparent,
                        )
                    }
                }
                else -> DeckLoadingCard(
                    title = "Signing in to the Command Deck",
                    status = statusText,
                    progress = null,
                    footnote = "Using the local host token · no pairing code needed",
                )
            }
        }
    }
}

@Composable
private fun DeckTopButton(
    label: String,
    onClick: () -> Unit,
    accent: Boolean = false,
    enabled: Boolean = true,
) {
    val shape = RoundedCornerShape(50)
    Surface(
        color = if (accent) GridGreen.copy(alpha = 0.14f) else PanelRaised,
        shape = shape,
        border = BorderStroke(
            1.dp,
            if (accent) GridGreen.copy(alpha = 0.45f) else PanelRaised,
        ),
        modifier = Modifier
            .clip(shape)
            .clickable(enabled = enabled, onClick = onClick),
    ) {
        Text(
            label,
            color = if (!enabled) Muted.copy(alpha = 0.55f) else if (accent) GridGreen else OnSurface,
            fontSize = 11.sp,
            fontWeight = if (accent) FontWeight.SemiBold else FontWeight.Medium,
            modifier = Modifier.padding(horizontal = 13.dp, vertical = 7.dp),
        )
    }
}

@Composable
private fun DeckLoadingCard(
    title: String,
    status: String,
    progress: Float?,
    footnote: String,
) {
    Box(
        Modifier
            .fillMaxSize()
            .background(
                Brush.radialGradient(
                    listOf(
                        GridGreen.copy(alpha = 0.10f),
                        Background,
                    )
                )
            ),
        contentAlignment = Alignment.Center,
    ) {
        Surface(
            color = Panel,
            shape = RoundedCornerShape(22.dp),
            border = BorderStroke(1.dp, PanelRaised),
            modifier = Modifier.widthIn(min = 360.dp, max = 460.dp),
        ) {
            Column(
                Modifier.padding(28.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                CircularProgressIndicator(
                    modifier = Modifier.size(30.dp),
                    color = GridGreen,
                    strokeWidth = 3.dp,
                )
                Text(
                    title,
                    color = OnSurface,
                    fontSize = 17.sp,
                    fontWeight = FontWeight.SemiBold,
                )
                Text(
                    status,
                    color = GridGreenDim,
                    fontSize = 12.sp,
                    fontFamily = FontFamily.Monospace,
                )
                if (progress != null) {
                    LinearProgressIndicator(
                        progress = { progress },
                        modifier = Modifier
                            .fillMaxWidth()
                            .height(6.dp)
                            .clip(RoundedCornerShape(50)),
                        color = GridGreen,
                        trackColor = PanelRaised,
                    )
                }
                Text(
                    footnote,
                    color = Muted,
                    fontSize = 10.sp,
                    fontFamily = FontFamily.Monospace,
                )
            }
        }
    }
}

@Composable
private fun DeckMessageCard(
    title: String,
    detail: String,
    primaryLabel: String,
    onPrimary: () -> Unit,
    secondaryLabel: String,
    onSecondary: () -> Unit,
) {
    Box(
        Modifier.fillMaxSize(),
        contentAlignment = Alignment.Center,
    ) {
        Surface(
            color = Panel,
            shape = RoundedCornerShape(22.dp),
            border = BorderStroke(1.dp, PanelRaised),
            modifier = Modifier.widthIn(min = 360.dp, max = 480.dp),
        ) {
            Column(
                Modifier.padding(26.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                Text(
                    title,
                    color = OnSurface,
                    fontSize = 17.sp,
                    fontWeight = FontWeight.SemiBold,
                )
                Text(
                    detail,
                    color = Muted,
                    fontSize = 12.sp,
                )
                Row(
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Button(
                        onClick = onPrimary,
                        colors = ButtonDefaults.buttonColors(
                            containerColor = GridGreen,
                            contentColor = OnAccent,
                        ),
                        shape = RoundedCornerShape(50),
                    ) {
                        Text(primaryLabel, fontSize = 12.sp)
                    }
                    TextButton(onClick = onSecondary) {
                        Text(secondaryLabel, color = GridGreenDim, fontSize = 12.sp)
                    }
                }
            }
        }
    }
}
