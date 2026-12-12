package com.aegis.core.network

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.IOException
import java.security.cert.CertificateException
import javax.net.ssl.SSLHandshakeException
import javax.net.ssl.SSLPeerUnverifiedException

class HeartbeatTlsFailureTest {

    @Test
    fun aCertificateFailureIsNotRetriedForever() {
        // This is the case that made a misconfigured device look merely offline: an
        // SSLHandshakeException is an IOException, so the generic retry branch swallowed it.
        assertTrue(
            HeartbeatWorker.isCertificateFailure(
                SSLHandshakeException("Trust anchor for certification path not found")
            )
        )
    }

    @Test
    fun aWrappedCertificateFailureIsStillDetected() {
        val wrapped = IOException(
            "handshake failed",
            SSLHandshakeException("java.security.cert.CertPathValidatorException")
        )
        assertTrue(HeartbeatWorker.isCertificateFailure(wrapped))
    }

    @Test
    fun aBareCertificateExceptionCounts() {
        assertTrue(HeartbeatWorker.isCertificateFailure(CertificateException("expired")))
    }

    @Test
    fun peerVerificationFailureCounts() {
        assertTrue(HeartbeatWorker.isCertificateFailure(SSLPeerUnverifiedException("hostname")))
    }

    @Test
    fun aPlainNetworkInterruptionIsStillRetried() {
        // Losing connectivity must stay retryable: it clears on its own.
        assertFalse(HeartbeatWorker.isCertificateFailure(IOException("connection reset")))
        assertFalse(HeartbeatWorker.isCertificateFailure(java.net.UnknownHostException("nas.local")))
    }
}
