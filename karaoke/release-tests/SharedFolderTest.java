import com.setupbox.karaoke.SharedFolder;

import java.io.File;
import java.nio.file.Files;

/**
 * Plain-Java checks for the sideload build's shared library folder (the one an uninstall keeps).
 *   javac -encoding UTF-8 -d build/rtest app/src/main/java/com/setupbox/karaoke/SharedFolder.java release-tests/SharedFolderTest.java
 *   java -cp build/rtest SharedFolderTest
 */
public class SharedFolderTest {
    static int failures = 0;

    static void check(String name, boolean ok) {
        System.out.println((ok ? "PASS  " : "FAIL  ") + name);
        if (!ok) failures++;
    }

    public static void main(String[] a) throws Exception {
        File tmp = Files.createTempDirectory("shared").toFile();
        File internal = new File(tmp, "internal/Android/data/pkg/files"), card = new File(tmp, "card/Android/data/pkg/files");
        internal.mkdirs();
        card.mkdirs();
        File[] dirs = {internal, card};

        check("no Karaoke folder anywhere -> null", SharedFolder.find(dirs) == null);
        new File(tmp, "card/Karaoke").mkdirs();
        check("an empty Karaoke folder is not picked", SharedFolder.find(dirs) == null);
        new File(tmp, "card/Karaoke").delete();
        new File(tmp, "internal/Karaoke/Cantopop").mkdirs();
        check("internal folder used when it is the only one", new File(tmp, "internal/Karaoke").equals(SharedFolder.find(dirs)));
        new File(tmp, "card/Karaoke/Cantopop").mkdirs();
        check("the removable card wins over internal", new File(tmp, "card/Karaoke").equals(SharedFolder.find(dirs)));
        check("an unmounted volume (null entry) is skipped", new File(tmp, "internal/Karaoke").equals(SharedFolder.find(new File[]{internal, null})));
        check("null / empty / not an app folder -> null", SharedFolder.find(null) == null && SharedFolder.find(new File[0]) == null
                && SharedFolder.find(new File[]{tmp}) == null);
        String in = new File(tmp, "internal/Karaoke").getPath();
        check("the remembered folder stays, even when a card appears", new File(in).equals(SharedFolder.choose(in, dirs)));
        String gone = new File(tmp, "nocard/Karaoke").getPath();
        check("remembered volume missing -> kept, no switch to another drive", new File(gone).equals(SharedFolder.choose(gone, dirs)));
        String moved = new File(tmp, "card/Old").getPath();
        check("remembered folder removed from a mounted volume -> search again", new File(tmp, "card/Karaoke").equals(SharedFolder.choose(moved, dirs)));
        System.out.println(failures == 0 ? "ALL PASSED" : failures + " FAILED");
        System.exit(failures == 0 ? 0 : 1);
    }
}
