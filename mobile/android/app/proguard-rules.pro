# ML Kit discovers these classes by manifest name and invokes public no-arg
# constructors reflectively. Firebase's class-only consumer rule preserves names
# but does not preserve these constructors in this minified Release build.
-keep class com.google.mlkit.common.internal.CommonComponentRegistrar {
    public <init>();
}
-keep class com.google.mlkit.vision.text.internal.TextRegistrar {
    public <init>();
}
-keep class com.google.mlkit.vision.common.internal.VisionCommonRegistrar {
    public <init>();
}
