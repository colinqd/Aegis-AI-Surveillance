# ProGuard rules for the release build.
#
# The app uses OkHttp, Room, WorkManager and TFLite. Their consumer rules ship inside the
# libraries, so the only rules needed here are for what reflection reaches and what the release
# build must not strip.

# Keep line numbers so a release crash report is still readable, but hide the original file names.
-keepattributes SourceFile,LineNumberTable
-renamesourcefileattribute SourceFile

# Room generates implementations looked up by name.
-keep class * extends androidx.room.RoomDatabase
-keep @androidx.room.Entity class *
-dontwarn androidx.room.paging.**

# TFLite loads its native bridge reflectively.
-keep class org.tensorflow.lite.** { *; }
-dontwarn org.tensorflow.lite.**

# OkHttp optionally references platform classes that are absent on Android.
-dontwarn okhttp3.internal.platform.**
-dontwarn org.conscrypt.**
-dontwarn org.bouncycastle.**
-dontwarn org.openjsse.**

# WorkManager instantiates workers by class name.
-keep class * extends androidx.work.ListenableWorker { <init>(...); }
