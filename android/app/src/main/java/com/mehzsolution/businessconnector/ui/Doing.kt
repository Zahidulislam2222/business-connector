package com.mehzsolution.businessconnector.ui

import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.compose.viewModel
import com.mehzsolution.businessconnector.Services
import com.mehzsolution.businessconnector.data.Answer
import kotlinx.coroutines.launch

val LocalServices = staticCompositionLocalOf<Services> { error("the app gives its parts at the start") }

/** Why something did not work: a code that the app has words for, and the server's own words for the rest. */
data class Trouble(val code: String, val words: String = "")

/** One question to the server at a time, which goes on when the phone is turned. */
class Doing : ViewModel() {
    var busy by mutableStateOf(false)
        private set
    var trouble by mutableStateOf<Trouble?>(null)

    fun <T> ask(question: suspend () -> Answer<T>, refused: (Answer.No) -> Boolean = { false }, then: suspend (T) -> Unit) {
        if (busy) return
        busy = true
        trouble = null
        viewModelScope.launch {
            try {
                when (val answer = question()) {
                    is Answer.Done -> then(answer.value)
                    is Answer.No -> if (!refused(answer)) {
                        trouble = Trouble(answer.problem.error, answer.problem.message)
                    }
                    Answer.NoSignal -> trouble = Trouble("no_signal")
                    Answer.Stopped -> trouble = Trouble("stopped")
                }
            } finally {
                busy = false
            }
        }
    }
}

@Composable
fun rememberDoing(name: String = "doing"): Doing = viewModel(key = name)
