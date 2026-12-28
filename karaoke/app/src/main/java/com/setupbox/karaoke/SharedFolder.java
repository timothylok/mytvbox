package com.setupbox.karaoke;

import java.io.File;

/** A "Karaoke" folder at the top of a storage volume, outside the app's own folders, so uninstalling the app keeps it. No Android classes. */
public final class SharedFolder {
    private SharedFolder() { }

    /**
     * The folder to use. remembered = the one used before (or null): it stays while it exists, and also while its volume is missing
     * (card out: show an empty library rather than switch to some other drive). It is forgotten when it was removed from a mounted volume.
     */
    public static File choose(String remembered, File[] appDirs) {
        File old = remembered == null ? null : new File(remembered);
        if (old != null && old.isDirectory()) return old;
        if (old != null && (old.getParentFile() == null || !old.getParentFile().isDirectory())) return old;
        return find(appDirs);
    }

    /** A folder with no sub-folder holds no song library (language folders): an empty "Karaoke" on a stick is not picked. */
    private static boolean hasSubFolder(File k) {
        File[] all = k.listFiles();
        if (all != null) for (File f : all) if (f.isDirectory()) return true;
        return false;
    }

    /**
     * appDirs = Context.getExternalFilesDirs(null): internal storage first, then SD card / USB ({volume}/Android/data/{app}/files;
     * an entry is null when its volume is not ready). -> the first removable volume's Karaoke folder, else the internal one, else null.
     */
    public static File find(File[] appDirs) {
        if (appDirs == null) return null;
        for (int i = 1; i <= appDirs.length; i++) {
            File d = appDirs[i % appDirs.length];                  // removable volumes first, internal (index 0) last
            while (d != null && !"Android".equals(d.getName())) d = d.getParentFile();
            if (d == null || d.getParentFile() == null) continue;
            File k = new File(d.getParentFile(), "Karaoke");
            if (hasSubFolder(k)) return k;
        }
        return null;
    }
}
