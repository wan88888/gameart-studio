// Unity 2022.3+ with the 2D Sprite package. Install under Assets/Editor.
using System;
using System.IO;
using System.Linq;
using UnityEngine;
using UnityEditor;
using UnityEditor.U2D.Sprites;
using UnityEngine.U2D;

public static class GameArtImport
{
    [Serializable] class Atlas { public int height, fps; public Frame[] frames; }
    [Serializable] class Frame { public string name; public int x, y, w, h; }

    [MenuItem("Assets/GameArt/Import Selected")]
    static void Import()
    {
        foreach (var asset in Selection.objects)
        {
            string path = AssetDatabase.GetAssetPath(asset);
            if (!path.EndsWith("/atlas.json")) continue;
            string folder = path.Substring(0, path.Length - "atlas.json".Length);
            string png = folder + "sheet.png";
            var atlas = JsonUtility.FromJson<Atlas>(File.ReadAllText(path));
            var importer = AssetImporter.GetAtPath(png) as TextureImporter;
            if (importer == null || atlas.frames == null || atlas.frames.Length == 0) continue;
            importer.textureType = TextureImporterType.Sprite;
            importer.spriteImportMode = SpriteImportMode.Multiple;
            importer.npotScale = TextureImporterNPOTScale.None;
            importer.mipmapEnabled = false;
            importer.SaveAndReimport();
            var factory = new SpriteDataProviderFactories();
            factory.Init();
            var data = factory.GetSpriteEditorDataProviderFromObject(importer);
            data.InitSpriteEditorDataProvider();
            var existing = data.GetSpriteRects();
            var cells = atlas.frames.Select(f => new SpriteRect {
                name = f.name, alignment = SpriteAlignment.Center, pivot = Vector2.one * .5f,
                rect = new Rect(f.x, atlas.height - f.y - f.h, f.w, f.h),
                spriteID = existing.FirstOrDefault(s => s.name == f.name)?.spriteID ?? GUID.Generate()
            }).ToArray();
            data.SetSpriteRects(cells);
            data.GetDataProvider<ISpriteNameFileIdDataProvider>().SetNameFileIdPairs(
                cells.Select(s => new SpriteNameFileIdPair(s.name, s.spriteID)).ToList());
            data.Apply();
            importer.SaveAndReimport();
            if (cells.Length < 2) continue;
            var sprites = AssetDatabase.LoadAllAssetsAtPath(png).OfType<Sprite>().ToDictionary(s => s.name);
            string dest = folder + "sequence.anim";
            var clip = AssetDatabase.LoadAssetAtPath<AnimationClip>(dest);
            bool create = clip == null;
            if (create) clip = new AnimationClip();
            clip.frameRate = atlas.fps;
            var keys = cells.Select((cell,i) => new ObjectReferenceKeyframe {
                time = i / (float)atlas.fps, value = sprites[cell.name]
            }).ToArray();
            AnimationUtility.SetObjectReferenceCurve(clip,
                EditorCurveBinding.PPtrCurve("", typeof(SpriteRenderer), "m_Sprite"), keys);
            if (create) AssetDatabase.CreateAsset(clip, dest);
            EditorUtility.SetDirty(clip);
        }
        AssetDatabase.SaveAssets();
    }
}
