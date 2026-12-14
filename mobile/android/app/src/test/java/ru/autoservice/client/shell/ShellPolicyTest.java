package ru.autoservice.client.shell;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

/**
 * Какие адреса оболочка открывает у себя — и, значит, кому достаётся мост
 * к токенам. Ошибка здесь не падает, а тихо отдаёт мост чужой странице.
 */
public class ShellPolicyTest {

    private final ShellPolicy prod = new ShellPolicy("https://mautoservice.ru/");

    @Test
    public void startsAtWebApp() {
        assertEquals("https://mautoservice.ru/app/", prod.startUrl());
        assertEquals("http://10.0.2.2:8000/app/", new ShellPolicy("http://10.0.2.2:8000").startUrl());
    }

    @Test
    public void webAppIsInternal() {
        assertTrue(prod.isInternal("https://mautoservice.ru/app/"));
        assertTrue(prod.isInternal("https://mautoservice.ru/app/#bookings"));
        assertTrue(prod.isInternal("https://mautoservice.ru/app/?invite=ABC123"));
        assertTrue(prod.isInternal("https://mautoservice.ru/app"));
        assertTrue(prod.isInternal("HTTPS://MAUTOSERVICE.RU/app/"));
        assertTrue(prod.isInternal("https://mautoservice.ru:443/app/"));
    }

    @Test
    public void restOfSiteOpensInBrowser() {
        assertFalse(prod.isInternal("https://mautoservice.ru/"));
        assertFalse(prod.isInternal("https://mautoservice.ru/i/ABC123"));
        assertFalse(prod.isInternal("https://mautoservice.ru/application/"));
        assertFalse(prod.isInternal("https://mautoservice.ru/admin/"));
    }

    @Test
    public void lookalikesAreForeign() {
        assertFalse(prod.isInternal("https://mautoservice.ru.evil.example/app/"));
        assertFalse(prod.isInternal("https://evil.example/app/?https://mautoservice.ru/app/"));
        assertFalse(prod.isInternal("https://evil.example/mautoservice.ru/app/"));
        assertFalse(prod.isInternal("https://www.mautoservice.ru/app/"));
        assertFalse(prod.isInternal("http://mautoservice.ru/app/"));  // без TLS — не свой
        assertFalse(prod.isInternal("https://mautoservice.ru:8443/app/"));
        assertFalse(prod.isInternal("https://moi-servis.ru/app/"));
        assertFalse(prod.isInternal("tel:+79001234567"));
        assertFalse(prod.isInternal("javascript:alert(1)"));
        assertFalse(prod.isInternal("not a url"));
        assertFalse(prod.isInternal(null));
    }

    @Test
    public void debugServerWithPort() {
        ShellPolicy local = new ShellPolicy("http://10.0.2.2:8765/");
        assertTrue(local.isInternal("http://10.0.2.2:8765/app/"));
        assertFalse(local.isInternal("http://10.0.2.2:8000/app/"));
    }

    @Test
    public void onlyClientTokensGoToKeystore() {
        assertEquals("access", ShellPolicy.storageKey("client.access"));
        assertEquals("refresh", ShellPolicy.storageKey("client.refresh"));
        assertNull(ShellPolicy.storageKey("staff.access"));
        assertNull(ShellPolicy.storageKey("client.invite"));
        assertNull(ShellPolicy.storageKey(null));
    }

    @Test
    public void clientCacheIsEncryptedButStaffDataIsNotExposed() {
        assertEquals("cache.garage.123", ShellPolicy.storageKey("client.cache.garage.123"));
        assertNull(ShellPolicy.storageKey("staff.cache.me"));
        assertNull(ShellPolicy.storageKey("client.cache." + new String(new char[140])));
    }
}
